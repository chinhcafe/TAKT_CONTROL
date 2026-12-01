"""StationController: the single entry point the API/UI/signal threads call.

* Thread-safe (one RLock): signal sources call from their own threads.
* Every mutation = engine call -> persist records + checkpoint in ONE transaction.
* Owns crash recovery: an open shift found at start-up waits for the worker's choice
  (resume / discard); signals are not counted until then.
* Owns the manager-editable "tunables" (SQLite overrides on top of the YAML file).
"""

from __future__ import annotations

import json
import logging
import random
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Callable

from ..config import ConfigError, Settings, apply_tunables, tunables_to_dict
from ..core.clock import Clock, Instant, SystemClock, iso_utc, parse_iso
from ..core.encourage import load_messages, pick_message
from ..core.models import (
    CycleKind,
    CycleRecord,
    IgnoreReason,
    InvalidProduct,
    InvalidTransition,
    HoldReasonRequired,
    ProductSpec,
    Record,
    ShiftEnded,
    ShiftProfile,
    TactError,
)
from ..core.shift import ShiftEngine
from ..core.summary import build_shift_summary
from ..linefile.model import LineDoc
from ..linefile.plan import Plan, plan_station, station_doc
from ..signals.base import SignalEvent
from ..storage.repository import Repository, profile_from_json
from .export import write_shift_csv

log = logging.getLogger(__name__)

# settings the line hub owns while this station is paired (the rest stays local)
LINE_MANAGED = ("line_name", "hold_reasons", "alerts", "limits")


class NoActiveShift(TactError):
    code = "no_active_shift"


class ShiftAlreadyOpen(TactError):
    code = "shift_already_open"


class RecoveryPending(TactError):
    code = "recovery_pending"


class UnknownHoldReason(TactError):
    code = "unknown_hold_reason"


class NotFound(TactError):
    code = "not_found"


class WorkerRequired(TactError):
    code = "worker_required"  # every position needs a worker picked from its roster before the shift starts


class UnknownWorker(TactError):
    code = "unknown_worker"


class ManagedByLine(TactError):
    code = "managed_by_line"  # this setting is owned by the line hub while the station is paired


class SettingsLocked(TactError):
    code = "settings_locked_during_shift"  # positions cannot change while a shift is open


class StationNotChosen(TactError):
    code = "station_not_chosen"  # a line file with several stations was loaded and nobody chose this Pi's station yet


class PlanChanged(TactError):
    code = "line_file_changed"  # the settings moved between the preview and the apply: preview again


@dataclass(frozen=True, slots=True)
class RecoveryInfo:
    shift_id: str
    profile_name: str
    started_utc: datetime
    last_seen_utc: datetime  # last checkpoint = last moment the app was known alive
    clock_behind: bool  # wall clock now < last_seen: no RTC / bad time after boot


def _new_id() -> str:
    return str(uuid.uuid4())


class StationController:
    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        clock: Clock | None = None,
        new_id: Callable[[], str] = _new_id,
        rng: random.Random | None = None,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.clock: Clock = clock or SystemClock()
        self._new_id = new_id
        self._rng = rng or random.Random()
        self._lock = threading.RLock()
        self._shift: ShiftEngine | None = None
        self._pending_row = None  # sqlite row of the open shift awaiting a resume/discard decision
        self._pending_info: RecoveryInfo | None = None
        self._listeners: list[Callable[[], None]] = []
        self._messages: dict | None = None
        # traceability context of the open shift, copied onto every persisted row
        self._ctx_base: dict = {}
        self._ctx_workers: dict[str, dict] = {}
        self._line: dict = self._load_line_state()
        self._load_tunables()
        self._tz = settings.tzinfo()
        self._detect_recovery()

    # ---------------------------------------------------------- listeners --
    def subscribe(self, callback: Callable[[], None]) -> None:
        """Called (outside the lock) after every state change; used by the WebSocket push."""
        self._listeners.append(callback)

    def _notify(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # a broken listener must never break counting
                log.exception("listener failed")

    # ----------------------------------------------------------- line (hub) ---
    def _load_line_state(self) -> dict:
        r = self.repo
        info = json.loads(r.get_meta("hub_line_json") or "{}")
        return {"paired": r.get_meta("hub_token") is not None, "hub_url": r.get_meta("hub_url") or "",
                "line_id": r.get_meta("hub_line_id") or "", "name": info.get("name", ""), "mode": info.get("mode", ""),
                "current_product": info.get("current_product"), "current_product_name": info.get("current_product_name"),
                "version": int(r.get_meta("hub_config_version") or 0), "connected": False,
                "last_sync_utc": None, "error": None}

    def line_info(self) -> dict:
        d = dict(self._line)
        d["outbox"] = self.repo.sync_count() if d["paired"] else 0
        d.pop("token", None)
        return d

    def line_credentials(self) -> tuple[str, str, str, str] | None:
        """(hub_url, line_id, station_id, token) while paired."""
        with self._lock:
            if not self._line["paired"]:
                return None
            return (self._line["hub_url"], self._line["line_id"], self.settings.station_id,
                    self.repo.get_meta("hub_token") or "")

    def bind_line(self, hub_url: str, line_id: str, token: str) -> None:
        """Pairing succeeded: remember the hub, start queueing every row for it, queue the recent past."""
        with self._lock:
            now = self.clock.now().utc
            with self.repo.transaction():
                self.repo.set_meta("hub_url", hub_url)
                self.repo.set_meta("hub_line_id", line_id)
                self.repo.set_meta("hub_token", token)
                self.repo.set_meta("hub_config_version", "0")
                self.repo.set_sync_logging(True)
                self.repo.backfill_sync_log(iso_utc(now - timedelta(days=14)))
            self._line.update(paired=True, hub_url=hub_url, line_id=line_id, version=0, error=None)
        self._notify()

    def unbind_line(self) -> None:
        with self._lock:
            with self.repo.transaction():
                for k in ("hub_url", "hub_line_id", "hub_token", "hub_config_version", "hub_line_json"):
                    self.repo.delete_meta(k)
                self.repo.set_sync_logging(False)
                self.repo.clear_sync_log()
                self.repo.detach_line_sources()
                # keep the last line values as local ones, so the station still behaves the same
                self.repo.set_setting("tunables", tunables_to_dict(self.settings), self.clock.now().utc)
                self.repo.set_setting("line_tunables", {}, self.clock.now().utc)
            self._line = self._load_line_state()
        self._notify()

    def apply_line_config(self, cfg: dict) -> None:
        """Install a config document pulled from the hub (products, shifts, roster, tunables)."""
        with self._lock:
            now = self.clock.now().utc
            line = cfg["line"]
            lt: dict = {"line_name": line["name"]}
            if cfg.get("hold_reasons"):
                lt["hold_reasons"] = cfg["hold_reasons"]
            if cfg.get("alerts"):
                lt["alerts"] = cfg["alerts"]
            if cfg.get("limits"):
                lt["limits"] = cfg["limits"]
            with self.repo.transaction():
                self.repo.sync_line_products(cfg.get("products", []), now)
                self.repo.sync_line_profiles(cfg.get("profiles", []))
                self.repo.sync_line_workers(cfg.get("workers", []), now)
                self.repo.set_setting("line_tunables", lt, now)
                self.repo.set_meta("hub_config_version", str(cfg["version"]))
                self.repo.set_meta("hub_line_json", json.dumps(line, ensure_ascii=False))
            try:
                apply_tunables(self.settings, lt)
            except ConfigError:
                log.exception("line tunables rejected")
            if self._shift is not None:
                self._shift.set_tunables(self.settings.alerts, self.settings.limits)
            self._line.update(version=cfg["version"], name=line["name"], mode=line["mode"],
                              current_product=line.get("current_product"),
                              current_product_name=line.get("current_product_name"))
        self._notify()

    def record_sync(self, ok: bool, error: str | None = None) -> None:
        with self._lock:
            self._line["connected"] = ok
            self._line["error"] = None if ok else error
            if ok:
                self._line["last_sync_utc"] = iso_utc(self.clock.now().utc)

    def outbox_batch(self, limit: int = 500) -> list[dict]:
        with self._lock:
            return self.repo.sync_pending(limit)

    def outbox_ack(self, seq: int) -> None:
        with self._lock:
            with self.repo.transaction():
                self.repo.sync_ack(seq)

    def status_for_hub(self) -> dict:
        """Compact live state sent along with every push (the hub shows it)."""
        snap = self.snapshot()
        return {
            "shift": snap["shift"]["profile_name"] if snap["shift"] else None,
            "shift_id": snap["shift"]["shift_id"] if snap["shift"] else None,
            # live accumulators: a run that is still open has no effective_s in the log yet, so the hub takes
            # these for the shift in progress (closed shifts are recomputed from the rows)
            "positions": [{"position_id": p["position_id"], "name": p["name"], "state": p["state"], "alert": p["alert"],
                           "product_code": p["product_code"], "actual_qty": p["actual_qty"], "target_qty": p["target_qty"],
                           "operating_s": p["operating_s"], "downtime_s": p["downtime_s"], "changeover_s": p["changeover_s"],
                           "worker_code": p["worker_code"], "worker_name": p["worker_name"]} for p in snap["positions"]],
            "recovery": bool(snap["recovery"]),
        }

    def change_worker(self, position_id: str, worker_code: str) -> None:
        """Another worker takes over this position in the middle of the shift (recorded, no password)."""
        with self._lock:
            engine = self._engine()
            engine.position(position_id)  # KeyError for an unknown position
            w = self.repo.get_worker(position_id, (worker_code or "").strip())
            if w is None:
                raise UnknownWorker(f"worker {worker_code!r} is not in the roster of {position_id}")
            cur = self._ctx_workers.get(position_id, {})
            if cur.get("worker_code") == w["code"]:
                return
            now = self.clock.now().utc
            row = {"id": self._new_id(), "shift_id": engine.shift_id, "position_id": position_id,
                   "position_name": cur.get("position_name") or position_id, "worker_code": w["code"],
                   "worker_name": w["name"], "prev_worker_code": cur.get("worker_code") or None, "at_utc": iso_utc(now),
                   "line_name": self._ctx_base.get("line_name"), "station_name": self._ctx_base.get("station_name")}
            with self.repo.transaction():
                self.repo.add_worker_change(row)
                self.repo.update_shift_worker(engine.shift_id, position_id, w["code"], w["name"])
            self._ctx_workers[position_id] = {**cur, "worker_code": w["code"], "worker_name": w["name"]}
        self._notify()

    # ---------------------------------------------------- traceability context --
    def _ctx(self, position_id: str) -> dict:
        return {**self._ctx_base, **self._ctx_workers.get(position_id, {})}

    def _load_context(self, shift_id: str) -> None:
        line, station, workers = self.repo.shift_context(shift_id)
        self._ctx_base = {"line_name": line, "station_name": station}
        self._ctx_workers = workers

    def list_workers(self, position_id: str | None = None) -> list[dict]:
        with self._lock:
            return self.repo.list_workers(position_id)

    # ------------------------------------------------------------ tunables --
    def _load_tunables(self) -> None:
        for key in ("tunables", "line_tunables"):  # the line's values win over local ones
            saved = self.repo.get_setting(key)
            if isinstance(saved, dict) and saved:
                try:
                    apply_tunables(self.settings, saved)
                except ConfigError:
                    log.exception("stored %s are invalid; ignored", key)

    def get_tunables(self) -> dict:
        with self._lock:
            return tunables_to_dict(self.settings)

    def shift_is_open(self) -> bool:
        with self._lock:
            return self._shift is not None

    def set_tunables(self, patch: dict) -> dict:
        """Validate, persist and apply an edit from the settings screen (manager only)."""
        with self._lock:
            if ("positions" in patch or "channel_map" in patch or "signals" in patch) and self._shift is not None:
                raise SettingsLocked("end the current shift before changing positions or the signal source")
            if self._line["paired"] and any(k in patch for k in LINE_MANAGED):
                raise ManagedByLine("managed by the line hub: " + ", ".join(k for k in LINE_MANAGED if k in patch))
            apply_tunables(self.settings, patch)  # raises ConfigError, settings untouched on error
            local = tunables_to_dict(self.settings)
            if self._line["paired"]:
                for k in LINE_MANAGED:
                    local.pop(k, None)
            with self.repo.transaction():
                self.repo.set_setting("tunables", local, self.clock.now().utc)
            if self._shift is not None:
                self._shift.set_tunables(self.settings.alerts, self.settings.limits)
            result = tunables_to_dict(self.settings)
        self._notify()
        return result

    # ----------------------------------------------------------- line file ---
    def _line_file_state(self) -> dict:
        r = self.repo

        def profile(p: ShiftProfile) -> dict:
            return {"name": p.name,
                    "start_time": p.start_time.strftime("%H:%M") if p.start_time else None,
                    "end_time": p.end_time.strftime("%H:%M") if p.end_time else None,
                    "breaks": [[w.start.strftime("%H:%M"), w.end.strftime("%H:%M")] for w in p.breaks]}

        product_src, profile_src = r.product_sources(), r.profile_sources()
        products = [{"code": p.code, "name": p.name, "target_tact_s": p.target_tact_s} for p in r.list_products()]
        profiles = [profile(p) for p in r.list_profiles()]
        workers = r.list_workers()
        return {
            "tunables": tunables_to_dict(self.settings),
            "paired": self._line["paired"],
            "line_id": self._line["line_id"] or r.get_meta("linefile_line_id") or "",
            "mode": self._line["mode"] or r.get_meta("linefile_line_mode") or "",
            "all_products": products,
            "all_profiles": profiles,
            "all_workers": workers,
            "products": [p for p in products if product_src.get(p["code"]) == "local"],
            "profiles": [p for p in profiles if profile_src.get(p["name"]) == "local"],
            "workers": [w for w in workers if w["source"] == "local"],
            "line_workers": {(w["position_id"], w["code"]) for w in workers if w["source"] == "line"},
            "station_key": r.get_meta("linefile_station_key") or None,
        }

    def preview_line_file(self, doc: LineDoc, station_key: str | None = None) -> Plan:
        with self._lock:
            return plan_station(doc, station_key, self._line_file_state())

    def apply_line_file(self, doc: LineDoc, station_key: str | None = None, expect_digest: str | None = None) -> Plan:
        """Write what the preview showed, all or nothing. Refused while a shift is open or waiting for recovery."""
        return self._apply_doc(doc, station_key, expect_digest, "all")

    # --- the Pi keeps the whole file, so its station can be changed on its own screen
    def _stored_doc(self) -> LineDoc | None:
        raw = self.repo.get_meta("linefile_doc")
        if not raw:
            return None
        try:
            return LineDoc.from_json(json.loads(raw))
        except (TypeError, ValueError, KeyError):
            log.exception("the stored line file cannot be read; ignored")
            return None

    def station_pending(self) -> bool:
        return self.repo.get_meta("linefile_station_pending") == "1"

    def line_stations(self) -> dict:
        """What the "this machine is station ..." card shows."""
        with self._lock:
            doc = self._stored_doc()
            if doc is None or not doc.stations:
                return {"has_file": False, "current": None, "pending": False, "stations": [], "shift_open": self._shift is not None}
            workers = doc.workers or []
            stations = []
            for s in doc.stations:
                ids = {p.position_id for p in s.positions}
                n = sum(1 for w in workers if w.station.casefold() in ("", s.key.casefold()) and (not w.position or w.position in ids))
                stations.append({"key": s.key, "name": s.name, "positions": len(s.positions), "workers": n})
            return {"has_file": True, "current": self.repo.get_meta("linefile_station_key") if not self.station_pending() else None,
                    "pending": self.station_pending(), "stations": stations,
                    "shift_open": self._shift is not None or self._pending_row is not None}

    def preview_station_change(self, station_key: str) -> Plan:
        with self._lock:
            doc = self._stored_doc()
            if doc is None:
                raise NotFound("no line file is stored on this machine")
            if not station_key:
                raise NotFound("choose a station")
            return plan_station(doc, station_key, self._line_file_state(), scope="station")

    def apply_station_change(self, station_key: str, expect_digest: str | None = None) -> Plan:
        """Change this machine to another station of the stored line file (positions, signals, roster only)."""
        with self._lock:
            doc = self._stored_doc()
            if doc is None:
                raise NotFound("no line file is stored on this machine")
            if not station_key:
                raise NotFound("choose a station")
            return self._apply_doc(doc, station_key, expect_digest, "station", keep_doc=True)

    def _apply_doc(self, doc: LineDoc, station_key: str | None, expect_digest: str | None, scope: str,
                   keep_doc: bool = False) -> Plan:
        with self._lock:
            if self._shift is not None or self._pending_row is not None:
                raise SettingsLocked("end the current shift before importing a line file")
            plan = plan_station(doc, station_key, self._line_file_state(), scope=scope)
            if expect_digest is not None and plan.digest != expect_digest:
                raise PlanChanged("the settings changed after the preview")
            draft = Settings(**{**self.settings.__dict__})
            if plan.tunables:
                apply_tunables(draft, plan.tunables)  # validates everything before the first write
            now = self.clock.now().utc
            with self.repo.transaction():
                if plan.products is not None:
                    self.repo.replace_local_products(plan.products, now)
                if plan.profiles is not None:
                    self.repo.replace_local_profiles(plan.profiles)
                if plan.workers is not None:
                    self.repo.replace_local_workers(plan.workers, now)
                if plan.tunables:
                    local = tunables_to_dict(draft)
                    if self._line["paired"]:
                        for k in LINE_MANAGED:
                            local.pop(k, None)
                    self.repo.set_setting("tunables", local, now)
                station = doc.station(plan.station) if plan.station else None
                if station is not None:
                    self.repo.set_meta("linefile_station_key", station.key)
                    self.repo.set_meta("linefile_station_order", str(station.order))
                    self.repo.set_meta("linefile_station_pending", "0")
                elif plan.deferred:
                    self.repo.set_meta("linefile_station_pending", "1")  # shifts wait until a station is chosen on the screen
                if not keep_doc and doc.stations:
                    self.repo.set_meta("linefile_doc", json.dumps(doc.to_json(), ensure_ascii=False))
                if doc.line_id and not keep_doc:
                    self.repo.set_meta("linefile_line_id", doc.line_id)
                if doc.mode and not keep_doc:
                    self.repo.set_meta("linefile_line_mode", doc.mode)
            if plan.tunables:
                apply_tunables(self.settings, plan.tunables)
        self._notify()
        return plan

    def export_line_doc(self) -> LineDoc:
        with self._lock:
            return station_doc(self._line_file_state(), self.repo.get_meta("linefile_station_key") or "T1",
                               int(self.repo.get_meta("linefile_station_order") or 1))

    def public_config(self) -> dict:
        s = self.settings
        t = tunables_to_dict(s)
        return {
            "station_id": s.station_id,
            "line_name": s.line_name,
            "station_name": s.station_name,
            "station_pending": self.station_pending(),
            "require_worker": s.require_worker,
            "hub_enabled": s.hub.enabled,
            "line": self.line_info(),
            "timezone": s.timezone,
            "layout": s.layout,
            "chart_points": s.chart_points,
            "positions": [{"id": p.position_id, "name": p.name} for p in s.positions],
            "alerts": t["alerts"],
            "limits": t["limits"],
            "sound": t["sound"],
            "hold_reasons": t["hold_reasons"],
            "dev_mode": s.dev_mode,
            "rate": float(getattr(self.clock, "speed", 1.0)),
        }

    # ------------------------------------------------------------ recovery --
    def _detect_recovery(self) -> None:
        row = self.repo.get_open_shift()
        if row is None:
            return
        ckpt = self.repo.load_checkpoint(row["id"])
        started = parse_iso(row["started_utc"])
        last_seen = ckpt[1] if ckpt else started
        now = self.clock.now()
        self._pending_row = row
        self._pending_info = RecoveryInfo(
            shift_id=row["id"],
            profile_name=profile_from_json(row["profile_json"]).name,
            started_utc=started,
            last_seen_utc=last_seen,
            clock_behind=now.utc < last_seen,
        )
        log.warning("open shift %s found at start-up; waiting for resume/discard", row["id"])

    def recovery_info(self) -> RecoveryInfo | None:
        with self._lock:
            return self._pending_info

    def _new_engine(self, shift_id: str, profile: ShiftProfile, started: Instant) -> ShiftEngine:
        s = self.settings
        return ShiftEngine(shift_id, profile, s.positions, self._tz, s.alerts, started, self._new_id, s.limits)

    def _restore_engine(self, now: Instant) -> ShiftEngine:
        row = self._pending_row
        assert row is not None
        ckpt = self.repo.load_checkpoint(row["id"])
        profile = profile_from_json(row["profile_json"])
        started = Instant(now.mono, parse_iso(row["started_utc"]))
        if ckpt is None:  # crashed before the first checkpoint: nothing was accumulated
            return self._new_engine(row["id"], profile, now)
        s = self.settings
        cycles = self.repo.load_cycle_entries(row["id"])
        return ShiftEngine.restore(
            ckpt[0], row["id"], profile, s.positions, self._tz, s.alerts, started, cycles, now,
            self._new_id, s.limits,
        )

    def resume_shift(self) -> None:
        """'Tiếp tục ca': keep counting. The outage is not counted towards the target."""
        with self._lock:
            if self._pending_row is None:
                raise InvalidTransition("no shift to resume")
            now = self.clock.now()
            self._shift = self._restore_engine(now)
            self._load_context(self._shift.shift_id)
            self._pending_row = self._pending_info = None
            with self.repo.transaction():
                self._checkpoint(now)
        self._notify()

    def discard_recovered_shift(self) -> str:
        """'Kết thúc ca' on the recovery dialog: close it as of the last moment it was alive."""
        with self._lock:
            if self._pending_row is None or self._pending_info is None:
                raise InvalidTransition("no shift to discard")
            now = self.clock.now()
            engine = self._restore_engine(now)
            self._load_context(engine.shift_id)
            # Same mono as the restored mark => zero accrual; only timestamps use last_seen.
            end_at = Instant(now.mono, self._pending_info.last_seen_utc)
            records = engine.end(end_at)
            shift_id = engine.shift_id
            with self.repo.transaction():
                self.repo.apply(self.settings.station_id, records, self._ctx)
                self.repo.close_shift(shift_id, end_at.utc, "recovered_discard")
            self._pending_row = self._pending_info = None
            self._export_quietly(shift_id)
        self._notify()
        return shift_id

    # --------------------------------------------------------------- shifts --
    def _engine(self) -> ShiftEngine:
        if self._pending_row is not None:
            raise RecoveryPending("resume or discard the interrupted shift first")
        if self._shift is None:
            raise NoActiveShift("no shift is open")
        return self._shift

    def _checkpoint(self, now: Instant) -> None:
        if self._shift is not None and not self._shift.ended:
            self._shift.tick(now)
            self.repo.save_checkpoint(self._shift.shift_id, self._shift.export_state(), now.utc)

    def _commit(self, records: list[Record], now: Instant) -> None:
        with self.repo.transaction():
            self.repo.apply(self.settings.station_id, records, self._ctx)
            self._checkpoint(now)

    def suggest_profile_id(self) -> int | None:
        """Profile whose start..end window contains the current local time (may cross midnight)."""
        now_local = self.clock.now().utc.astimezone(self._tz).time()
        for p in self.repo.list_profiles():
            if p.start_time and p.end_time and _in_window(now_local, p.start_time, p.end_time):
                return p.profile_id
        return None

    def _resolve_workers(self, workers: dict[str, str] | None) -> list[dict]:
        """Validate the worker picked for each position against its roster."""
        picked = workers or {}
        out: list[dict] = []
        for p in self.settings.positions:
            code = (picked.get(p.position_id) or "").strip()
            if not code:
                if self.settings.require_worker:
                    raise WorkerRequired(f"pick a worker for {p.position_id}")
                out.append({"position_id": p.position_id, "position_name": p.name, "worker_code": "", "worker_name": ""})
                continue
            w = self.repo.get_worker(p.position_id, code)
            if w is None:
                raise UnknownWorker(f"worker {code!r} is not in the roster of {p.position_id}")
            out.append({"position_id": p.position_id, "position_name": p.name,
                        "worker_code": w["code"], "worker_name": w["name"]})
        return out

    def start_shift(self, profile: ShiftProfile, workers: dict[str, str] | None = None) -> str:
        """Open a shift. `workers` maps position_id -> worker code picked from that position's roster."""
        with self._lock:
            if self._pending_row is not None:
                raise RecoveryPending("resume or discard the interrupted shift first")
            if self._shift is not None:
                raise ShiftAlreadyOpen("a shift is already open")
            if self.station_pending():
                raise StationNotChosen("choose this machine's station first (Settings > Workers)")
            rows = self._resolve_workers(workers)
            now = self.clock.now()
            shift_id = self._new_id()
            engine = self._new_engine(shift_id, profile, now)
            s = self.settings
            with self.repo.transaction():
                self.repo.insert_shift(shift_id, s.station_id, profile, now.utc, s.line_name, s.station_name, rows)
                self._shift = engine
                self._load_context(shift_id)
                self._checkpoint(now)
        self._notify()
        return shift_id

    def end_shift(self) -> dict:
        """End the shift, auto-export CSV. Returns {"shift_id", "files"}."""
        with self._lock:
            engine = self._engine()
            now = self.clock.now()
            records = engine.end(now)
            with self.repo.transaction():
                self.repo.apply(self.settings.station_id, records, self._ctx)
                self.repo.close_shift(engine.shift_id, now.utc, "manual")
            self._shift = None
            files = self._export_quietly(engine.shift_id)
        self._notify()
        return {"shift_id": engine.shift_id, "files": [str(f) for f in files]}

    # ------------------------------------------------------------ positions --
    def start_position(self, position_id: str, product_code: str) -> None:
        with self._lock:
            engine = self._engine()
            product = self.repo.get_product(product_code)
            if product is None:
                raise InvalidProduct(f"unknown product {product_code!r}")
            now = self.clock.now()
            records = engine.position(position_id).start(product, now)
            self._commit(records, now)
        self._notify()

    def stop_position(self, position_id: str) -> None:
        with self._lock:
            engine = self._engine()
            now = self.clock.now()
            self._commit(engine.position(position_id).stop(now), now)
        self._notify()

    def start_hold(self, position_id: str) -> None:
        """'Chế độ chờ' on: the cycle clock and the target freeze, downtime starts."""
        with self._lock:
            engine = self._engine()
            now = self.clock.now()
            self._commit(engine.position(position_id).hold_start(now), now)
        self._notify()

    def end_hold(self, position_id: str, reason_code: str, note: str = "") -> None:
        """'Chế độ chờ' off. A cause is mandatory ('other' also needs a written note)."""
        with self._lock:
            engine = self._engine()
            reason = self.settings.hold_reason((reason_code or "").strip())
            if reason is None:
                if not (reason_code or "").strip():
                    raise HoldReasonRequired("a cause is required to end a hold")
                raise UnknownHoldReason(f"unknown hold reason {reason_code!r}")
            if reason.requires_note and not (note or "").strip():
                raise HoldReasonRequired("this cause needs a written note")
            now = self.clock.now()
            self._commit(engine.position(position_id).hold_end(now, reason.code, note), now)
        self._notify()

    def manual_add(self, position_id: str, restart_cycle: bool = False) -> None:
        with self._lock:
            engine = self._engine()
            now = self.clock.now()
            self._commit(engine.position(position_id).manual_add(now, restart_cycle), now)
        self._notify()

    def undo_last(self, position_id: str) -> None:
        with self._lock:
            engine = self._engine()
            now = self.clock.now()
            self._commit(engine.position(position_id).undo_last(now), now)
        self._notify()

    # -------------------------------------------------------------- signals --
    def handle_signal(self, event: SignalEvent) -> None:
        """Entry point for SignalSource callbacks (any thread). Never raises."""
        try:
            with self._lock:
                position_id = self.settings.signals.channel_map.get(event.channel_id)
                if position_id is None:
                    log.warning("signal on unmapped channel %r ignored", event.channel_id)
                    return
                if self._pending_row is not None:
                    log.info("signal on %s ignored: %s", event.channel_id, IgnoreReason.AWAITING_RESUME.value)
                    return
                if self._shift is None:
                    log.info("signal on %s ignored: no open shift", event.channel_id)
                    return
                records = self._shift.position(position_id).signal(event.at)
                self._commit(records, self.clock.now())
                counted = any(isinstance(r, CycleRecord) and r.kind is CycleKind.NORMAL for r in records)
            log.debug("signal %s %s", event.channel_id, "counted" if counted else "ignored")
        except ShiftEnded:
            log.info("signal after shift end ignored")
        except Exception:
            log.exception("failed to handle signal %r", event)
            return
        self._notify()

    # ------------------------------------------------------------ heartbeat --
    def heartbeat(self) -> None:
        """Call every `settings.heartbeat_s`. Refreshes the 'last seen alive' checkpoint."""
        with self._lock:
            if self._shift is None or self._shift.ended:
                return
            now = self.clock.now()
            with self.repo.transaction():
                self._checkpoint(now)

    # ----------------------------------------------------------------- views --
    def snapshot(self) -> dict:
        with self._lock:
            now = self.clock.now()
            out: dict = {
                "station_id": self.settings.station_id,
                "now_utc": iso_utc(now.utc),
                "rate": float(getattr(self.clock, "speed", 1.0)),
                "line_name": self.settings.line_name,
                "station_name": self.settings.station_name,
                "line": self.line_info(),
                "shift": None,
                "recovery": None,
                "positions": [],
            }
            if self._pending_info is not None:
                i = self._pending_info
                out["recovery"] = {
                    "shift_id": i.shift_id,
                    "profile_name": i.profile_name,
                    "started_utc": iso_utc(i.started_utc),
                    "last_seen_utc": iso_utc(i.last_seen_utc),
                    "clock_behind": i.clock_behind,
                }
            if self._shift is not None:
                out["line_name"] = self._ctx_base.get("line_name") or self.settings.line_name
                out["station_name"] = self._ctx_base.get("station_name") or self.settings.station_name
                out["shift"] = {
                    "shift_id": self._shift.shift_id,
                    "profile_name": self._shift.profile.name,
                    "started_utc": iso_utc(self._shift.started.utc),
                }
                out["positions"] = []
                for s in self._shift.snapshots(now):
                    d = s.to_dict()
                    w = self._ctx_workers.get(s.position_id, {})
                    d["worker_code"] = w.get("worker_code", "")
                    d["worker_name"] = w.get("worker_name", "")
                    out["positions"].append(d)
            return out

    def chart(self, position_id: str, limit: int | None = None) -> dict:
        with self._lock:
            pos = self._engine().position(position_id)
            n = limit or self.settings.chart_points
            return {
                "position_id": position_id,
                "version": pos.chart_version(),
                "points": pos.chart_points(n),
                "noise": pos.noise_points(n),
            }

    def events_after(self, after_seq: int = 0, limit: int = 500) -> list[dict]:
        with self._lock:
            return self.repo.events_after(after_seq, limit)

    # --------------------------------------------------- history / summary --
    def list_shifts(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return self.repo.list_shifts(limit)

    def _summary_raw(self, shift_id: str) -> tuple[dict, dict]:
        shift = self.repo.get_shift(shift_id)
        if shift is None:
            raise NotFound(f"unknown shift {shift_id!r}")
        shift["profile_name"] = profile_from_json(shift["profile_json"]).name
        # Positions of that shift = positions that left records, falling back to current config.
        events = self.repo.shift_events(shift_id)
        runs = self.repo.list_runs(shift_id)
        gaps = self.repo.list_gaps(shift_id)
        holds = self.repo.list_holds(shift_id)
        line, station, workers = self.repo.shift_context(shift_id)
        # names as they were when the shift ran (snapshot), falling back to the current config
        names = {p.position_id: p.name for p in self.settings.positions}
        names.update({pid: w["position_name"] for pid, w in workers.items() if w.get("position_name")})
        seen = list(dict.fromkeys(list(workers) + [g["position_id"] for g in gaps]
                                  + [r["position_id"] for r in runs] + [e["position_id"] for e in events]))
        order = [pid for pid in names if pid in seen] + [pid for pid in seen if pid not in names]
        positions = [(pid, names.get(pid, pid)) for pid in order]
        summary = build_shift_summary(shift, positions, runs, gaps, holds, events)
        summary["line_name"], summary["station_name"] = line, station
        summary["worker_changes"] = self.repo.list_worker_changes(shift_id)
        undone = {e["ref_uuid"] for e in events if e["kind"] == "undo"}
        for p in summary["positions"]:
            w = workers.get(p["position_id"], {})
            p["worker_code"], p["worker_name"] = w.get("worker_code", ""), w.get("worker_name", "")
            by: dict[str, dict] = {}
            for e in events:
                if e["position_id"] != p["position_id"] or e["kind"] not in ("normal", "manual") or e["uuid"] in undone:
                    continue
                a = by.setdefault(e.get("worker_code") or "", {"worker_code": e.get("worker_code") or "",
                                                               "worker_name": e.get("worker_name") or "", "qty": 0, "t": []})
                a["qty"] += 1
                if e["tact_s"] is not None and not e["flag"]:
                    a["t"].append(e["tact_s"])
            p["workers"] = [{"worker_code": a["worker_code"], "worker_name": a["worker_name"], "qty": a["qty"],
                             "worker_cycle_s": sum(a["t"]) / len(a["t"]) if a["t"] else None} for a in by.values()]
        return summary, {"events": events, "runs": runs}

    def shift_summary(self, shift_id: str) -> dict:
        """Summary for the end-of-shift screen, including the rule-picked encouragement line."""
        with self._lock:
            summary, _ = self._summary_raw(shift_id)
            if self._messages is None:
                self._messages = load_messages(Path(self.settings.messages_path))
            t = summary["totals"]
            summary["message"] = pick_message(self._messages, t["ratio"], t["pct_on_tact"], self._rng)
            summary["hold_reasons"] = {r.code: r.label for r in self.settings.hold_reasons}
            return summary

    def export_shift(self, shift_id: str) -> list[Path]:
        with self._lock:
            summary, raw = self._summary_raw(shift_id)
            return write_shift_csv(summary, raw["events"], raw["runs"], Path(self.settings.exports_dir), self._tz)

    def _export_quietly(self, shift_id: str) -> list[Path]:
        try:
            return self.export_shift(shift_id)
        except Exception:  # export problems must never block ending a shift
            log.exception("CSV export failed for shift %s", shift_id)
            return []


def _in_window(t: time, start: time, end: time) -> bool:
    if start <= end:
        return start <= t < end
    return t >= start or t < end  # crosses midnight
