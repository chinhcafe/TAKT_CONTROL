"""SQLite repository. All access is serialised by the caller (StationController lock)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Iterator

from ..core.breaks import BreakWindow, parse_hhmm
from ..core.clock import iso_utc, parse_iso
from ..core.models import (
    CycleEntry,
    CycleKind,
    CycleRecord,
    GapClosed,
    HoldClosed,
    HoldOpened,
    ProductSpec,
    Record,
    RunClosed,
    RunOpened,
    ShiftProfile,
)
from .schema import MIGRATIONS, SCHEMA_VERSION


def profile_to_json(p: ShiftProfile) -> str:
    return json.dumps(
        {
            "name": p.name,
            "start_time": p.start_time.strftime("%H:%M") if p.start_time else None,
            "end_time": p.end_time.strftime("%H:%M") if p.end_time else None,
            "breaks": [[w.start.strftime("%H:%M"), w.end.strftime("%H:%M")] for w in p.breaks],
            "profile_id": p.profile_id,
        }
    )


def profile_from_json(text: str) -> ShiftProfile:
    d = json.loads(text)
    return ShiftProfile(
        name=d["name"],
        breaks=tuple(BreakWindow(parse_hhmm(a), parse_hhmm(b)) for a, b in d["breaks"]),
        start_time=parse_hhmm(d["start_time"]) if d.get("start_time") else None,
        end_time=parse_hhmm(d["end_time"]) if d.get("end_time") else None,
        profile_id=d.get("profile_id"),
    )


class Repository:
    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        # isolation_level=None: we manage transactions explicitly via transaction().
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")  # safe with WAL; fewer SD-card syncs
        self._migrate()
        # once the station is paired with a line hub every changed row is also queued in sync_log (the outbox)
        self.sync_logging = self.get_meta("hub_token") is not None

    def close(self) -> None:
        self._db.close()

    # ------------------------------------------------------------- plumbing --
    @contextmanager
    def transaction(self) -> Iterator[None]:
        if self._db.in_transaction:  # nested: join the outer transaction
            yield
            return
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        else:
            self._db.execute("COMMIT")

    def _migrate(self) -> None:
        self._db.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        row = self._db.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
        current = row["v"] or 0
        if current > SCHEMA_VERSION:
            raise RuntimeError(f"database schema {current} is newer than this app ({SCHEMA_VERSION})")
        for v in range(current + 1, SCHEMA_VERSION + 1):
            with self.transaction():
                # drop whole-line and trailing "--" comments first, so a ';' inside one cannot split a statement
                sql = "\n".join(line.split("--", 1)[0] for line in MIGRATIONS[v].splitlines())
                for stmt in sql.split(";"):
                    if stmt.strip():
                        self._db.execute(stmt)
                self._db.execute("INSERT INTO schema_version(version) VALUES (?)", (v,))

    # ----------------------------------------------------------------- meta --
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        r = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_meta(self, key: str, value: str) -> None:
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    def delete_meta(self, key: str) -> None:
        self._db.execute("DELETE FROM meta WHERE key=?", (key,))

    def detach_line_sources(self) -> None:
        """After unpairing: keep what the line pushed, but it becomes locally editable."""
        for tbl in ("products", "shift_profiles", "workers"):
            self._db.execute(f"UPDATE {tbl} SET source='local' WHERE source='line'")

    def clear_sync_log(self) -> None:
        self._db.execute("DELETE FROM sync_log")

    # ------------------------------------------------------------- products --
    def upsert_product(self, p: ProductSpec, now: datetime) -> None:
        self._db.execute(
            """INSERT INTO products(code, name, target_tact_s, active, updated_utc)
               VALUES (?, ?, ?, 1, ?)
               ON CONFLICT(code) DO UPDATE SET name=excluded.name,
                   target_tact_s=excluded.target_tact_s, active=1, updated_utc=excluded.updated_utc""",
            (p.code, p.name, p.target_tact_s, iso_utc(now)),
        )

    def get_product(self, code: str) -> ProductSpec | None:
        r = self._db.execute(
            "SELECT code, name, target_tact_s FROM products WHERE code=? AND active=1", (code,)
        ).fetchone()
        return ProductSpec(r["code"], r["name"], r["target_tact_s"]) if r else None

    def list_products(self) -> list[ProductSpec]:
        rows = self._db.execute(
            "SELECT code, name, target_tact_s FROM products WHERE active=1 ORDER BY code"
        ).fetchall()
        return [ProductSpec(r["code"], r["name"], r["target_tact_s"]) for r in rows]

    def product_sources(self) -> dict[str, str]:
        return {r["code"]: r["source"] for r in self._db.execute("SELECT code, source FROM products WHERE active=1")}

    def profile_sources(self) -> dict[str, str]:
        return {r["name"]: r["source"] for r in self._db.execute("SELECT name, source FROM shift_profiles WHERE active=1")}

    def deactivate_product(self, code: str, now: datetime) -> None:
        self._db.execute(
            "UPDATE products SET active=0, updated_utc=? WHERE code=?", (iso_utc(now), code)
        )

    # ------------------------------------------------------- shift profiles --
    def save_profile(self, p: ShiftProfile) -> int:
        breaks = json.dumps([[w.start.strftime("%H:%M"), w.end.strftime("%H:%M")] for w in p.breaks])
        st = p.start_time.strftime("%H:%M") if p.start_time else None
        en = p.end_time.strftime("%H:%M") if p.end_time else None
        if p.profile_id is not None:
            self._db.execute(
                "UPDATE shift_profiles SET name=?, start_time=?, end_time=?, breaks_json=? WHERE id=?",
                (p.name, st, en, breaks, p.profile_id),
            )
            return p.profile_id
        cur = self._db.execute(
            "INSERT INTO shift_profiles(name, start_time, end_time, breaks_json) VALUES (?,?,?,?)",
            (p.name, st, en, breaks),
        )
        return int(cur.lastrowid)

    def deactivate_profile(self, profile_id: int) -> None:
        self._db.execute("UPDATE shift_profiles SET active=0 WHERE id=?", (profile_id,))

    def list_profiles(self) -> list[ShiftProfile]:
        rows = self._db.execute("SELECT * FROM shift_profiles WHERE active=1 ORDER BY id").fetchall()
        return [self._profile_row(r) for r in rows]

    def get_profile(self, profile_id: int) -> ShiftProfile | None:
        r = self._db.execute("SELECT * FROM shift_profiles WHERE id=?", (profile_id,)).fetchone()
        return self._profile_row(r) if r else None

    @staticmethod
    def _profile_row(r: sqlite3.Row) -> ShiftProfile:
        return ShiftProfile(
            name=r["name"],
            breaks=tuple(BreakWindow(parse_hhmm(a), parse_hhmm(b)) for a, b in json.loads(r["breaks_json"])),
            start_time=parse_hhmm(r["start_time"]) if r["start_time"] else None,
            end_time=parse_hhmm(r["end_time"]) if r["end_time"] else None,
            profile_id=r["id"],
        )

    # --------------------------------------------------------------- outbox ---
    _SYNC_KEYS = {"events": "uuid", "runs": "id", "holds": "id", "gaps": "id", "shifts": "id",
                  "worker_changes": "id"}

    def _log(self, tbl: str, key: str) -> None:
        if not self.sync_logging:
            return
        r = self._db.execute(f"SELECT * FROM {tbl} WHERE {self._SYNC_KEYS[tbl]}=?", (key,)).fetchone()
        if r is not None:
            self._db.execute("INSERT INTO sync_log(tbl, key, payload_json) VALUES (?,?,?)",
                             (tbl, key, json.dumps(dict(r), ensure_ascii=False)))

    def _log_shift_workers(self, shift_id: str) -> None:
        if not self.sync_logging:
            return
        for r in self._db.execute("SELECT * FROM shift_workers WHERE shift_id=?", (shift_id,)).fetchall():
            self._db.execute("INSERT INTO sync_log(tbl, key, payload_json) VALUES (?,?,?)",
                             ("shift_workers", f"{r['shift_id']}|{r['position_id']}", json.dumps(dict(r), ensure_ascii=False)))

    def sync_pending(self, limit: int = 500) -> list[dict]:
        return [{"seq": r["seq"], "tbl": r["tbl"], "key": r["key"], "payload": json.loads(r["payload_json"])}
                for r in self._db.execute("SELECT * FROM sync_log ORDER BY seq LIMIT ?", (limit,)).fetchall()]

    def sync_ack(self, upto_seq: int) -> None:
        self._db.execute("DELETE FROM sync_log WHERE seq<=?", (upto_seq,))

    def sync_count(self) -> int:
        return self._db.execute("SELECT COUNT(*) c FROM sync_log").fetchone()["c"]

    def set_sync_logging(self, on: bool) -> None:
        self.sync_logging = on

    def backfill_sync_log(self, since_utc: str) -> int:
        """Queue everything of the shifts started since `since_utc` (used right after pairing)."""
        before = self.sync_count()
        for sh in self._db.execute("SELECT id FROM shifts WHERE started_utc>=?", (since_utc,)).fetchall():
            sid = sh["id"]
            self._log("shifts", sid)
            self._log_shift_workers(sid)
            for tbl in ("events", "runs", "holds", "gaps", "worker_changes"):
                key = self._SYNC_KEYS[tbl]
                for r in self._db.execute(f"SELECT {key} k FROM {tbl} WHERE shift_id=?", (sid,)).fetchall():
                    self._log(tbl, r["k"])
        return self.sync_count() - before

    # --------------------------------------------------------------- shifts --
    def insert_shift(
        self,
        shift_id: str,
        station_id: str,
        profile: ShiftProfile,
        started: datetime,
        line_name: str = "",
        station_name: str = "",
        workers: Iterable[dict] = (),
    ) -> None:
        """`workers`: dicts with position_id, position_name, worker_code, worker_name (snapshot)."""
        self._db.execute(
            """INSERT INTO shifts(id, station_id, profile_id, profile_json, started_utc, status,
                                  line_name, station_name)
               VALUES (?,?,?,?,?, 'open', ?, ?)""",
            (shift_id, station_id, profile.profile_id, profile_to_json(profile), iso_utc(started),
             line_name, station_name),
        )
        for w in workers:
            self._db.execute(
                """INSERT INTO shift_workers(shift_id, position_id, position_name, worker_code, worker_name)
                   VALUES (?,?,?,?,?)""",
                (shift_id, w["position_id"], w["position_name"], w["worker_code"], w["worker_name"]),
            )
        self._log("shifts", shift_id)
        self._log_shift_workers(shift_id)

    def shift_context(self, shift_id: str) -> tuple[str, str, dict[str, dict]]:
        """(line_name, station_name, {position_id: {position_name, worker_code, worker_name}})."""
        s = self._db.execute("SELECT line_name, station_name FROM shifts WHERE id=?", (shift_id,)).fetchone()
        rows = self._db.execute("SELECT * FROM shift_workers WHERE shift_id=?", (shift_id,)).fetchall()
        workers = {
            r["position_id"]: {"position_name": r["position_name"], "worker_code": r["worker_code"],
                               "worker_name": r["worker_name"]}
            for r in rows
        }
        return ((s["line_name"] or "") if s else "", (s["station_name"] or "") if s else "", workers)

    # -------------------------------------------------------------- workers --
    def add_worker(self, position_id: str, code: str, name: str, now: datetime) -> None:
        """Add one worker to a position's roster (re-adding a removed code reactivates and renames it)."""
        self._db.execute(
            """INSERT INTO workers(position_id, code, name, active, updated_utc) VALUES (?,?,?,1,?)
               ON CONFLICT(position_id, code) DO UPDATE SET name=excluded.name, active=1,
                   updated_utc=excluded.updated_utc""",
            (position_id, code, name, iso_utc(now)),
        )

    LINE_WIDE = "*"  # roster scope of workers pushed by the line hub: valid on every position of the line

    def list_workers(self, position_id: str | None = None) -> list[dict]:
        """Roster of a position = its own workers + the line-wide ones (own entry wins on the same code)."""
        sql = "SELECT position_id, code, name, source FROM workers WHERE active=1"
        args: list = []
        if position_id is not None:
            sql += " AND (position_id=? OR position_id=?)"
            args += [position_id, self.LINE_WIDE]
        sql += " ORDER BY code, position_id"
        out: dict[str, dict] = {}
        for r in self._db.execute(sql, args).fetchall():
            d = dict(r)
            if position_id is not None:
                if d["code"] in out and d["position_id"] == self.LINE_WIDE:
                    continue
                if d["position_id"] == self.LINE_WIDE:
                    d["position_id"] = position_id
                out[d["code"]] = d
            else:
                out[f"{d['position_id']}|{d['code']}"] = d
        return sorted(out.values(), key=lambda d: (d["position_id"], d["code"]))

    def get_worker(self, position_id: str, code: str) -> dict | None:
        r = self._db.execute(
            "SELECT position_id, code, name, source FROM workers WHERE code=? AND active=1 "
            "AND (position_id=? OR position_id=?) ORDER BY position_id='*' LIMIT 1",
            (code, position_id, self.LINE_WIDE),
        ).fetchone()
        return dict(r) if r else None

    # ------------------------------------------------- catalogue imported from a line file --
    # Each one makes the LOCAL entries equal `items`. Entries pushed by the line hub are never deactivated.
    def replace_local_products(self, items: list[dict], now: datetime) -> None:
        self._db.execute("UPDATE products SET active=0, updated_utc=? WHERE source='local' AND active=1", (iso_utc(now),))
        for it in items:
            self.upsert_product(ProductSpec(it["code"], it["name"], float(it["target_tact_s"])), now)
            self._db.execute("UPDATE products SET source='local' WHERE code=?", (it["code"],))

    def replace_local_profiles(self, items: list[dict]) -> None:
        self._db.execute("UPDATE shift_profiles SET active=0 WHERE source='local'")
        for it in items:  # upsert by name: a name that was retired before comes back with its old id
            self._db.execute(
                """INSERT INTO shift_profiles(name, start_time, end_time, breaks_json, active, source) VALUES (?,?,?,?,1,'local')
                   ON CONFLICT(name) DO UPDATE SET start_time=excluded.start_time, end_time=excluded.end_time,
                       breaks_json=excluded.breaks_json, active=1, source='local'""",
                (it["name"], it.get("start_time"), it.get("end_time"), json.dumps(it.get("breaks", []))),
            )

    def replace_local_workers(self, items: list[dict], now: datetime) -> None:
        self._db.execute("UPDATE workers SET active=0, updated_utc=? WHERE source='local' AND active=1", (iso_utc(now),))
        for it in items:
            self.add_worker(it["position_id"], it["code"], it["name"], now)
            self._db.execute("UPDATE workers SET source='local' WHERE position_id=? AND code=?",
                             (it["position_id"], it["code"]))

    # ----------------------------------------------- catalogue pushed by the line hub --
    def sync_line_products(self, items: list[dict], now: datetime) -> None:
        """Make the line-sourced products equal `items`; local ones are never touched."""
        self._db.execute("UPDATE products SET active=0 WHERE source='line'")
        for it in items:
            self._db.execute(
                """INSERT INTO products(code, name, target_tact_s, active, updated_utc, source) VALUES (?,?,?,1,?, 'line')
                   ON CONFLICT(code) DO UPDATE SET name=excluded.name, target_tact_s=excluded.target_tact_s,
                       active=1, updated_utc=excluded.updated_utc, source='line'""",
                (it["code"], it["name"], float(it["target_tact_s"]), iso_utc(now)),
            )

    def sync_line_profiles(self, items: list[dict]) -> None:
        self._db.execute("UPDATE shift_profiles SET active=0 WHERE source='line'")
        for it in items:
            breaks = json.dumps(it.get("breaks", []))
            self._db.execute(
                """INSERT INTO shift_profiles(name, start_time, end_time, breaks_json, active, source) VALUES (?,?,?,?,1,'line')
                   ON CONFLICT(name) DO UPDATE SET start_time=excluded.start_time, end_time=excluded.end_time,
                       breaks_json=excluded.breaks_json, active=1, source='line'""",
                (it["name"], it.get("start_time"), it.get("end_time"), breaks),
            )

    def sync_line_workers(self, items: list[dict], now: datetime) -> None:
        self._db.execute("UPDATE workers SET active=0 WHERE source='line'")
        for it in items:
            self._db.execute(
                """INSERT INTO workers(position_id, code, name, active, updated_utc, source) VALUES (?,?,?,1,?, 'line')
                   ON CONFLICT(position_id, code) DO UPDATE SET name=excluded.name, active=1,
                       updated_utc=excluded.updated_utc, source='line'""",
                (self.LINE_WIDE, it["code"], it["name"], iso_utc(now)),
            )

    # ------------------------------------------------------- mid-shift hand-over --
    def update_shift_worker(self, shift_id: str, position_id: str, worker_code: str, worker_name: str) -> None:
        self._db.execute("UPDATE shift_workers SET worker_code=?, worker_name=? WHERE shift_id=? AND position_id=?",
                         (worker_code, worker_name, shift_id, position_id))
        self._log_shift_workers(shift_id)

    def add_worker_change(self, row: dict) -> None:
        self._db.execute(
            """INSERT INTO worker_changes(id, shift_id, position_id, position_name, worker_code, worker_name,
                                          prev_worker_code, at_utc, line_name, station_name)
               VALUES (:id,:shift_id,:position_id,:position_name,:worker_code,:worker_name,:prev_worker_code,
                       :at_utc,:line_name,:station_name)""", row)
        self._log("worker_changes", row["id"])

    def list_worker_changes(self, shift_id: str) -> list[dict]:
        return [dict(r) for r in self._db.execute(
            "SELECT * FROM worker_changes WHERE shift_id=? ORDER BY at_utc", (shift_id,)).fetchall()]

    def deactivate_worker(self, position_id: str, code: str, now: datetime) -> None:
        self._db.execute(
            "UPDATE workers SET active=0, updated_utc=? WHERE position_id=? AND code=?",
            (iso_utc(now), position_id, code),
        )

    def close_shift(self, shift_id: str, ended: datetime, reason: str) -> None:
        self._db.execute(
            "UPDATE shifts SET status='closed', ended_utc=?, end_reason=? WHERE id=?",
            (iso_utc(ended), reason, shift_id),
        )
        self._db.execute("DELETE FROM checkpoints WHERE shift_id=?", (shift_id,))
        self._log("shifts", shift_id)

    def get_open_shift(self) -> sqlite3.Row | None:
        return self._db.execute(
            "SELECT * FROM shifts WHERE status='open' ORDER BY started_utc DESC LIMIT 1"
        ).fetchone()

    # ---------------------------------------------------------- checkpoints --
    def save_checkpoint(self, shift_id: str, state: dict, saved: datetime) -> None:
        self._db.execute(
            """INSERT INTO checkpoints(shift_id, state_json, saved_utc) VALUES (?,?,?)
               ON CONFLICT(shift_id) DO UPDATE SET state_json=excluded.state_json, saved_utc=excluded.saved_utc""",
            (shift_id, json.dumps(state), iso_utc(saved)),
        )

    def load_checkpoint(self, shift_id: str) -> tuple[dict, datetime] | None:
        r = self._db.execute("SELECT * FROM checkpoints WHERE shift_id=?", (shift_id,)).fetchone()
        return (json.loads(r["state_json"]), parse_iso(r["saved_utc"])) if r else None

    # -------------------------------------------------------------- records --
    def _run_product(self, run_id: str | None) -> tuple[str | None, str | None]:
        if not run_id:
            return None, None
        r = self._db.execute("SELECT product_code, product_name FROM runs WHERE id=?", (run_id,)).fetchone()
        return (r["product_code"], r["product_name"]) if r else (None, None)

    def apply(
        self,
        station_id: str,
        records: Iterable[Record],
        ctx: Callable[[str], dict] | None = None,
    ) -> None:
        """Persist engine records. `ctx(position_id)` supplies line_name, station_name, position_name,
        worker_code and worker_name, which are copied onto every row (traceability)."""
        empty = {"line_name": None, "station_name": None, "position_name": None,
                 "worker_code": None, "worker_name": None}
        with self.transaction():
            for rec in records:
                c = {**empty, **(ctx(rec.position_id) if ctx is not None and hasattr(rec, "position_id") else {})}
                if isinstance(rec, CycleRecord):
                    pcode, pname = self._run_product(rec.run_id)
                    self._db.execute(
                        """INSERT INTO events(uuid, station_id, shift_id, run_id, position_id, kind,
                                              ts_utc, tact_s, target_tact_s, reason, ref_uuid, flag,
                                              line_name, station_name, position_name, worker_code,
                                              worker_name, product_code, product_name)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (rec.uuid, station_id, rec.shift_id, rec.run_id, rec.position_id, rec.kind.value,
                         iso_utc(rec.at.utc), rec.tact_s, rec.target_tact_s, rec.reason, rec.ref_uuid,
                         rec.flag, c["line_name"], c["station_name"], c["position_name"], c["worker_code"],
                         c["worker_name"], pcode, pname),
                    )
                elif isinstance(rec, RunOpened):
                    self._db.execute(
                        """INSERT INTO runs(id, shift_id, position_id, run_no, product_code, product_name,
                                            target_tact_s, started_utc, position_name, worker_code, worker_name)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (rec.run_id, rec.shift_id, rec.position_id, rec.run_no, rec.product.code,
                         rec.product.name, rec.product.target_tact_s, iso_utc(rec.at.utc),
                         c["position_name"], c["worker_code"], c["worker_name"]),
                    )
                elif isinstance(rec, RunClosed):
                    self._db.execute(
                        """UPDATE runs SET ended_utc=?, effective_s=?, break_s=?, abandoned_cycle_s=?, hold_s=?
                           WHERE id=?""",
                        (iso_utc(rec.at.utc), rec.effective_s, rec.break_s, rec.abandoned_cycle_s,
                         rec.hold_s, rec.run_id),
                    )
                elif isinstance(rec, HoldOpened):
                    self._db.execute(
                        """INSERT INTO holds(id, shift_id, position_id, run_id, started_utc,
                                             position_name, worker_code, worker_name)
                           VALUES (?,?,?,?,?,?,?,?)""",
                        (rec.hold_id, rec.shift_id, rec.position_id, rec.run_id, iso_utc(rec.at.utc),
                         c["position_name"], c["worker_code"], c["worker_name"]),
                    )
                elif isinstance(rec, HoldClosed):
                    self._db.execute(
                        "UPDATE holds SET ended_utc=?, effective_s=?, reason=?, note=? WHERE id=?",
                        (iso_utc(rec.at.utc), rec.effective_s, rec.reason, rec.note, rec.hold_id),
                    )
                elif isinstance(rec, GapClosed):
                    self._db.execute(
                        """INSERT INTO gaps(id, shift_id, position_id, kind, started_utc, ended_utc, effective_s)
                           VALUES (?,?,?,?,?,?,?)""",
                        (rec.gap_id, rec.shift_id, rec.position_id, rec.kind.value,
                         iso_utc(rec.started_utc), iso_utc(rec.ended_utc), rec.effective_s),
                    )
                else:  # pragma: no cover
                    raise TypeError(f"unknown record {rec!r}")
                if isinstance(rec, CycleRecord):
                    self._log("events", rec.uuid)
                elif isinstance(rec, (RunOpened, RunClosed)):
                    self._log("runs", rec.run_id)
                elif isinstance(rec, (HoldOpened, HoldClosed)):
                    self._log("holds", rec.hold_id)
                elif isinstance(rec, GapClosed):
                    self._log("gaps", rec.gap_id)

    # --------------------------------------------------------------- queries --
    def load_cycle_entries(self, shift_id: str) -> dict[str, list[CycleEntry]]:
        """Rebuild the engine's in-memory cycle list for a shift from the event log."""
        rows = self._db.execute(
            "SELECT * FROM events WHERE shift_id=? ORDER BY seq", (shift_id,)
        ).fetchall()
        undone = {r["ref_uuid"] for r in rows if r["kind"] == CycleKind.UNDO.value}
        out: dict[str, list[CycleEntry]] = {}
        for r in rows:
            is_noise = r["kind"] == CycleKind.IGNORED.value and r["reason"] == "too_short"
            if r["kind"] not in (CycleKind.NORMAL.value, CycleKind.MANUAL.value) and not is_noise:
                continue
            out.setdefault(r["position_id"], []).append(
                CycleEntry(
                    uuid=r["uuid"],
                    run_id=r["run_id"],
                    kind=CycleKind(r["kind"]),
                    tact_s=r["tact_s"],
                    target_tact_s=r["target_tact_s"],
                    at_utc=parse_iso(r["ts_utc"]),
                    valid=r["uuid"] not in undone,
                    flag=r["flag"],
                )
            )
        return out

    def events_after(self, after_seq: int = 0, limit: int = 500, shift_id: str | None = None) -> list[dict]:
        """Cursor-based feed: strictly increasing `seq`, safe to poll from a central collector."""
        sql = "SELECT * FROM events WHERE seq > ?"
        args: list = [after_seq]
        if shift_id:
            sql += " AND shift_id = ?"
            args.append(shift_id)
        sql += " ORDER BY seq LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def count_events(self, kind: str | None = None) -> int:
        if kind:
            return self._db.execute("SELECT COUNT(*) c FROM events WHERE kind=?", (kind,)).fetchone()["c"]
        return self._db.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]

    # ---------------------------------------------------------- settings ----
    def get_setting(self, key: str) -> object | None:
        r = self._db.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(r["value_json"]) if r else None

    def set_setting(self, key: str, value: object, now: datetime) -> None:
        self._db.execute(
            """INSERT INTO settings(key, value_json, updated_utc) VALUES (?,?,?)
               ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_utc=excluded.updated_utc""",
            (key, json.dumps(value, ensure_ascii=False), iso_utc(now)),
        )

    def all_settings(self) -> dict[str, object]:
        return {r["key"]: json.loads(r["value_json"]) for r in self._db.execute("SELECT * FROM settings")}

    # ----------------------------------------------------------- history ----
    def list_shifts(self, limit: int = 50) -> list[dict]:
        rows = self._db.execute(
            "SELECT id, station_id, profile_json, started_utc, ended_utc, status, end_reason, "
            "line_name, station_name FROM shifts ORDER BY started_utc DESC LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["profile_name"] = profile_from_json(d.pop("profile_json")).name
            out.append(d)
        return out

    def get_shift(self, shift_id: str) -> dict | None:
        r = self._db.execute("SELECT * FROM shifts WHERE id=?", (shift_id,)).fetchone()
        return dict(r) if r else None

    def shift_events(self, shift_id: str) -> list[dict]:
        return [dict(r) for r in self._db.execute(
            "SELECT * FROM events WHERE shift_id=? ORDER BY seq", (shift_id,)).fetchall()]

    def list_holds(self, shift_id: str) -> list[dict]:
        return [dict(r) for r in self._db.execute(
            "SELECT * FROM holds WHERE shift_id=? ORDER BY started_utc", (shift_id,)).fetchall()]

    def list_runs(self, shift_id: str) -> list[dict]:
        return [dict(r) for r in self._db.execute(
            "SELECT * FROM runs WHERE shift_id=? ORDER BY position_id, run_no", (shift_id,)).fetchall()]

    def list_gaps(self, shift_id: str) -> list[dict]:
        return [dict(r) for r in self._db.execute(
            "SELECT * FROM gaps WHERE shift_id=? ORDER BY started_utc", (shift_id,)).fetchall()]
