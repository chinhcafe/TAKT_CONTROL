"""Hub persistence: lines, stations, pairing codes, users, and the rows the stations push.

Everything lives in the same SQLite file as the station's own data (schema v4, hub_* tables).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

from ..config import POSITION_ID_RE
from ..core.alerts import AlertThresholds
from ..core.clock import Clock, iso_utc, parse_iso
from ..core.limits import CycleLimits
from ..core.models import TactError
from ..service.auth import hash_password, verify_password
from ..storage.repository import Repository

LINE_ID_RE = POSITION_ID_RE  # a-z, 0-9, _ ; starts with a letter; max 16
PAIRING_TTL = timedelta(minutes=15)
DEFAULT_ADMIN = "admin"
DEFAULT_PASSWORD = "admin"
MODES = ("flow", "independent")


class HubError(TactError):
    code = "hub_error"


class InvalidLine(HubError):
    code = "invalid_line"


class InvalidPairingCode(HubError):
    code = "invalid_pairing_code"


class UnknownLine(HubError):
    code = "unknown_line"


class UnknownStation(HubError):
    code = "unknown_station"


class StationAuthFailed(HubError):
    code = "station_auth_failed"


class InvalidConfig(HubError):
    code = "invalid_line_config"


def _h(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class _Result:
    """A fully fetched result: nothing is left open on the connection once `execute` returns."""

    def __init__(self, rows: list, rowcount: int) -> None:
        self._rows, self.rowcount = rows, rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list:
        return list(self._rows)

    def __iter__(self):
        return iter(self._rows)


class _HubDb:
    """The hub's own SQLite connection plus a lock.

    The hub endpoints run in FastAPI's thread pool while the station's controller thread uses `Repository`'s
    connection; sharing one sqlite3 connection between threads lets a COMMIT/ROLLBACK of one thread reset the cursor
    another thread is reading (rows with missing columns). A separate connection (WAL allows it) + a lock that is
    held for a whole transaction + results fetched inside the lock removes that.
    """

    def __init__(self, repo: Repository) -> None:
        if repo.path == ":memory:":  # a second connection would be a different database: share, the lock still helps
            self._c = repo._db
        else:
            self._c = sqlite3.connect(repo.path, check_same_thread=False, isolation_level=None, timeout=10.0)
            self._c.row_factory = sqlite3.Row
            self._c.execute("PRAGMA journal_mode=WAL")
            self._c.execute("PRAGMA synchronous=NORMAL")
        self._lock = threading.RLock()

    def execute(self, sql: str, params=()) -> _Result:
        with self._lock:
            cur = self._c.execute(sql, params)
            rows = cur.fetchall() if cur.description else []
            return _Result(rows, cur.rowcount)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._lock:
            if self._c.in_transaction:
                yield
                return
            self._c.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._c.execute("ROLLBACK")
                raise
            else:
                self._c.execute("COMMIT")

    def close(self) -> None:
        if self._c is not None:
            with self._lock:
                try:
                    self._c.close()
                except sqlite3.Error:
                    pass


class HubStore:
    def __init__(self, repo: Repository, clock: Clock) -> None:
        self.repo = repo
        self.db = _HubDb(repo)
        self.clock = clock

    def close(self) -> None:
        self.db.close()

    def _now(self) -> str:
        return iso_utc(self.clock.now().utc)

    # ------------------------------------------------------------------ users --
    def ensure_default_admin(self) -> None:
        if self.db.execute("SELECT 1 FROM hub_users LIMIT 1").fetchone() is None:
            self.create_user(DEFAULT_ADMIN, DEFAULT_PASSWORD, "admin", "Quản trị", must_change=True)

    def create_user(self, username: str, password: str, role: str, display_name: str = "",
                    lines: list[str] | None = None, must_change: bool = True) -> None:
        if not re.match(r"^[a-z][a-z0-9_.-]{1,31}$", username):
            raise HubError("username: a-z, 0-9, _ . - ; starts with a letter; 2-32 chars")
        if role not in ("admin", "leader"):
            raise HubError("role must be admin or leader")
        with self.db.transaction():
            self.db.execute(
                """INSERT INTO hub_users(username, password_hash, role, display_name, must_change, active)
                   VALUES (?,?,?,?,?,1)
                   ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash, role=excluded.role,
                       display_name=excluded.display_name, must_change=excluded.must_change, active=1""",
                (username, hash_password(password), role, display_name, 1 if must_change else 0))
            self.set_user_lines(username, lines or [])

    def get_user(self, username: str) -> dict | None:
        r = self.db.execute("SELECT * FROM hub_users WHERE username=? AND active=1", (username,)).fetchone()
        return dict(r) if r else None

    def verify_user(self, username: str, password: str) -> dict | None:
        u = self.get_user(username)
        return u if u and verify_password(password, u["password_hash"]) else None

    def set_password(self, username: str, new_password: str) -> None:
        with self.db.transaction():
            self.db.execute("UPDATE hub_users SET password_hash=?, must_change=0 WHERE username=?",
                            (hash_password(new_password), username))

    def set_user_lines(self, username: str, lines: list[str]) -> None:
        self.db.execute("DELETE FROM hub_user_lines WHERE username=?", (username,))
        for lid in lines:
            self.db.execute("INSERT INTO hub_user_lines(username, line_id) VALUES (?,?)", (username, lid))

    def user_lines(self, username: str) -> list[str]:
        return [r["line_id"] for r in self.db.execute(
            "SELECT line_id FROM hub_user_lines WHERE username=? ORDER BY line_id", (username,)).fetchall()]

    def list_users(self) -> list[dict]:
        return [{"username": r["username"], "role": r["role"], "display_name": r["display_name"],
                 "lines": self.user_lines(r["username"])}
                for r in self.db.execute("SELECT * FROM hub_users WHERE active=1 ORDER BY username").fetchall()]

    def deactivate_user(self, username: str) -> None:
        with self.db.transaction():
            self.db.execute("UPDATE hub_users SET active=0 WHERE username=?", (username,))

    # ------------------------------------------------------------------ lines --
    def create_line(self, line_id: str, name: str, mode: str = "flow") -> None:
        if not LINE_ID_RE.match(line_id):
            raise InvalidLine("line id: a-z, 0-9, _ ; starts with a letter; max 16 chars")
        if mode not in MODES:
            raise InvalidLine("mode must be flow or independent")
        if not name.strip():
            raise InvalidLine("line name must not be empty")
        with self.db.transaction():
            self.db.execute(
                """INSERT INTO hub_lines(id, name, mode, config_json, updated_utc) VALUES (?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name, mode=excluded.mode, active=1,
                       config_version=hub_lines.config_version+1, updated_utc=excluded.updated_utc""",
                (line_id, name.strip(), mode, json.dumps(self._default_config()), self._now()))

    @staticmethod
    def _default_config() -> dict:
        return {"products": [], "profiles": [], "workers": [], "hold_reasons": None, "alerts": None, "limits": None}

    def get_line(self, line_id: str) -> dict:
        r = self.db.execute("SELECT * FROM hub_lines WHERE id=? AND active=1", (line_id,)).fetchone()
        if r is None:
            raise UnknownLine(f"unknown line {line_id!r}")
        d = dict(r)
        d["config"] = {**self._default_config(), **json.loads(d.pop("config_json"))}
        return d

    def list_lines(self, allowed: list[str] | None = None) -> list[dict]:
        out = []
        for r in self.db.execute("SELECT id FROM hub_lines WHERE active=1 ORDER BY id").fetchall():
            if allowed is None or r["id"] in allowed:
                out.append(self.get_line(r["id"]))
        return out

    def update_line(self, line_id: str, name: str | None = None, mode: str | None = None,
                    current_product: str | None = None, clear_product: bool = False) -> int:
        line = self.get_line(line_id)
        name = line["name"] if name is None else name.strip()
        mode = line["mode"] if mode is None else mode
        if mode not in MODES or not name:
            raise InvalidLine("invalid name or mode")
        product = line["current_product"]
        if clear_product:
            product = None
        elif current_product is not None:
            codes = {p["code"] for p in line["config"]["products"]}
            if current_product not in codes:
                raise InvalidConfig(f"current product {current_product!r} is not in the line catalogue")
            product = current_product
        with self.db.transaction():
            self.db.execute(
                "UPDATE hub_lines SET name=?, mode=?, current_product=?, config_version=config_version+1, updated_utc=? WHERE id=?",
                (name, mode, product, self._now(), line_id))
        return self.get_line(line_id)["config_version"]

    def set_config(self, line_id: str, patch: dict) -> int:
        """Validate and merge a config edit; bumps config_version. Returns the new version."""
        line = self.get_line(line_id)
        cfg = dict(line["config"])
        unknown = set(patch) - set(cfg)
        if unknown:
            raise InvalidConfig(f"unknown config key(s): {', '.join(sorted(unknown))}")
        for key, val in patch.items():
            cfg[key] = self._validate(key, val)
        codes = {p["code"] for p in cfg["products"]}
        if line["current_product"] and line["current_product"] not in codes:
            raise InvalidConfig("the line's current product would disappear from the catalogue")
        with self.db.transaction():
            self.db.execute(
                "UPDATE hub_lines SET config_json=?, config_version=config_version+1, updated_utc=? WHERE id=?",
                (json.dumps(cfg, ensure_ascii=False), self._now(), line_id))
        return self.get_line(line_id)["config_version"]

    @staticmethod
    def _validate(key: str, val):
        try:
            if key == "products":
                out, seen = [], set()
                for p in val:
                    code, name, tact = str(p["code"]).strip(), str(p["name"]).strip(), float(p["target_tact_s"])
                    if not code or not name or not tact > 0 or code in seen:
                        raise ValueError(f"bad product {p!r}")
                    seen.add(code)
                    out.append({"code": code, "name": name, "target_tact_s": tact})
                return out
            if key == "profiles":
                out = []
                for p in val:
                    breaks = [[str(a), str(b)] for a, b in p.get("breaks", [])]
                    if len(breaks) > 3 or not str(p["name"]).strip():
                        raise ValueError(f"bad profile {p!r}")
                    for a, b in breaks:
                        if not (re.match(r"^\d{1,2}:\d{2}$", a) and re.match(r"^\d{1,2}:\d{2}$", b)) or a == b:
                            raise ValueError(f"bad break {a}-{b}")
                    out.append({"name": str(p["name"]).strip(), "start_time": p.get("start_time") or None,
                                "end_time": p.get("end_time") or None, "breaks": breaks})
                return out
            if key == "workers":
                seen: set[str] = set()
                out = []
                for w in val:
                    code, name = str(w["code"]).strip(), str(w["name"]).strip()
                    if not code or not name or code in seen:
                        raise ValueError(f"bad worker {w!r}")
                    seen.add(code)
                    out.append({"code": code, "name": name})
                return out
            if key == "hold_reasons":
                if val is None:
                    return None
                codes = [str(r["code"]) for r in val]
                if not codes or len(set(codes)) != len(codes) or any(not r["label"].strip() for r in val):
                    raise ValueError("hold reasons need unique codes and labels")
                return [{"code": str(r["code"]), "label": str(r["label"]), "requires_note": bool(r.get("requires_note", False))}
                        for r in val]
            if key == "alerts":
                if val is None:
                    return None
                a = AlertThresholds(**val)
                if a.red_s > a.orange_s:
                    raise ValueError("red_s must be <= orange_s")
                return {"orange_s": a.orange_s, "red_s": a.red_s, "orange_max_frac": a.orange_max_frac,
                        "red_max_frac": a.red_max_frac}
            if key == "limits":
                if val is None:
                    return None
                lim = CycleLimits(**val)
                return {"floor_pct": lim.floor_pct, "ceiling_pct": lim.ceiling_pct, "short_policy": lim.short_policy}
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidConfig(f"{key}: {exc}") from exc
        raise InvalidConfig(f"unknown config key {key!r}")

    def station_config(self, line_id: str) -> dict:
        """What a station downloads: the line identity and every line-managed setting."""
        line = self.get_line(line_id)
        cur = line["current_product"]
        name = next((p["name"] for p in line["config"]["products"] if p["code"] == cur), None) if cur else None
        return {
            "version": line["config_version"],
            "line": {"id": line["id"], "name": line["name"], "mode": line["mode"],
                     "current_product": cur, "current_product_name": name},
            **line["config"],
        }

    # --------------------------------------------------------------- pairing ---
    def create_pairing(self, line_id: str, station_order: int = 1) -> dict:
        self.get_line(line_id)
        code = secrets.token_hex(4).upper()  # e.g. 9F3A12CC
        expires = self.clock.now().utc + PAIRING_TTL
        with self.db.transaction():
            self.db.execute("DELETE FROM hub_pairing WHERE expires_utc<?", (self._now(),))
            self.db.execute("INSERT INTO hub_pairing(code_hash, line_id, station_order, expires_utc) VALUES (?,?,?,?)",
                            (_h(code), line_id, int(station_order), iso_utc(expires)))
        return {"code": code, "expires_utc": iso_utc(expires), "line_id": line_id}

    def pair_station(self, code: str, station_id: str, station_name: str) -> dict:
        """Consume a pairing code and register the station. Returns {line_id, token, order}."""
        row = self.db.execute("SELECT * FROM hub_pairing WHERE code_hash=?", (_h(code.strip().upper()),)).fetchone()
        if row is None or parse_iso(row["expires_utc"]) < self.clock.now().utc:
            raise InvalidPairingCode("unknown or expired pairing code")
        token = secrets.token_urlsafe(32)
        with self.db.transaction():
            self.db.execute("DELETE FROM hub_pairing WHERE code_hash=?", (row["code_hash"],))
            self.db.execute(
                """INSERT INTO hub_stations(station_id, line_id, station_name, station_order, token_hash, paired_utc)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(station_id) DO UPDATE SET line_id=excluded.line_id, station_name=excluded.station_name,
                       station_order=excluded.station_order, token_hash=excluded.token_hash, paired_utc=excluded.paired_utc""",
                (station_id, row["line_id"], station_name, row["station_order"], _h(token), self._now()))
        return {"line_id": row["line_id"], "token": token, "order": row["station_order"]}

    def authenticate_station(self, station_id: str, token: str) -> dict:
        r = self.db.execute("SELECT * FROM hub_stations WHERE station_id=?", (station_id,)).fetchone()
        if r is None or not token or not hmac.compare_digest(r["token_hash"], _h(token)):
            raise StationAuthFailed("station not paired or wrong token")
        return dict(r)

    def list_stations(self, line_id: str | None = None) -> list[dict]:
        sql = "SELECT * FROM hub_stations" + (" WHERE line_id=?" if line_id else "") + " ORDER BY station_order, station_id"
        out = []
        for r in self.db.execute(sql, (line_id,) if line_id else ()).fetchall():
            d = dict(r)
            d.pop("token_hash")
            d["status"] = json.loads(d.pop("status_json")) if d.get("status_json") else None
            out.append(d)
        return out

    def get_station(self, station_id: str) -> dict:
        r = self.db.execute("SELECT * FROM hub_stations WHERE station_id=?", (station_id,)).fetchone()
        if r is None:
            raise UnknownStation(station_id)
        return dict(r)

    def update_station(self, station_id: str, order: int | None = None, name: str | None = None) -> None:
        self.get_station(station_id)
        with self.db.transaction():
            if order is not None:
                self.db.execute("UPDATE hub_stations SET station_order=? WHERE station_id=?", (int(order), station_id))
            if name is not None:
                self.db.execute("UPDATE hub_stations SET station_name=? WHERE station_id=?", (name, station_id))

    def remove_station(self, station_id: str) -> None:
        self.get_station(station_id)
        with self.db.transaction():
            self.db.execute("DELETE FROM hub_stations WHERE station_id=?", (station_id,))

    def touch_station(self, station_id: str, status: dict | None, sent_utc: str | None) -> None:
        offset = None
        if sent_utc:
            try:
                offset = (self.clock.now().utc - parse_iso(sent_utc)).total_seconds()
            except ValueError:
                offset = None
        with self.db.transaction():
            self.db.execute(
                "UPDATE hub_stations SET last_seen_utc=?, clock_offset_s=COALESCE(?, clock_offset_s), "
                "status_json=COALESCE(?, status_json) WHERE station_id=?",
                (self._now(), offset, json.dumps(status, ensure_ascii=False) if status is not None else None, station_id))

    # ------------------------------------------------------------------ rows ---
    def ingest(self, station_id: str, rows: list[dict]) -> int:
        """Upsert the pushed rows (idempotent). Returns the highest `seq` seen."""
        top = 0
        with self.db.transaction():
            for r in rows:
                payload = r["payload"]
                shift_id = payload.get("shift_id") or (payload.get("id") if r["tbl"] == "shifts" else None)
                self.db.execute(
                    """INSERT INTO hub_rows(station_id, tbl, key, shift_id, payload_json) VALUES (?,?,?,?,?)
                       ON CONFLICT(station_id, tbl, key) DO UPDATE SET payload_json=excluded.payload_json,
                           shift_id=excluded.shift_id""",
                    (station_id, r["tbl"], str(r["key"]), shift_id, json.dumps(payload, ensure_ascii=False)))
                top = max(top, int(r["seq"]))
        return top

    def rows(self, station_id: str, tbl: str, shift_ids: list[str] | None = None) -> list[dict]:
        if shift_ids is None:
            cur = self.db.execute("SELECT payload_json FROM hub_rows WHERE station_id=? AND tbl=?", (station_id, tbl))
            return [json.loads(r["payload_json"]) for r in cur.fetchall()]
        out: list[dict] = []
        for sid in shift_ids:
            cur = self.db.execute("SELECT payload_json FROM hub_rows WHERE station_id=? AND tbl=? AND shift_id=?",
                                  (station_id, tbl, sid))
            out += [json.loads(r["payload_json"]) for r in cur.fetchall()]
        return out
