"""FastAPI application: REST API (versioned /api/v1), WebSocket push and the static UI.

Rules:
  * Workers need no password: select product, Start/Stop, hold, start/end shift.
  * Everything under /api/v1/admin requires the X-Admin-Token header - verified here on the
    server for every call (hiding buttons in the UI is not security).
  * Errors are JSON {"error": <stable code>, "message": ...}; the UI maps codes to Vietnamese.
  * /api/dev/* exists only when settings.dev_mode is true.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import time as dtime
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, Header, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__, linefile
from ..linefile.sample import sample
from .xlsx_response import xlsx_response
from ..config import SUGGESTED_GPIO_PINS, ConfigError, Settings, signals_from_patch
from ..core.breaks import BreakWindow, parse_hhmm
from ..core.models import (
    HoldActive,
    HoldReasonRequired,
    InvalidProduct,
    InvalidTransition,
    NothingToUndo,
    ProductSpec,
    ShiftEnded,
    ShiftProfile,
    TactError,
)
from ..service.auth import AdminAuth, AuthError, InvalidPassword, Locked, PasswordChangeRequired, TokenInvalid, WeakPassword
from ..hub.auth import Forbidden, HubAuth
from ..hub.service import HubService
from ..hub.store import (
    HubStore,
    InvalidConfig,
    InvalidLine,
    InvalidPairingCode,
    StationAuthFailed,
    UnknownLine,
    UnknownStation,
)
from ..service.sync import LineSync, SyncError
from ..signals.host import SignalHost, SignalStartError
from ..service.controller import (
    ManagedByLine,
    NoActiveShift,
    NotFound,
    PlanChanged,
    StationNotChosen,
    RecoveryPending,
    SettingsLocked,
    ShiftAlreadyOpen,
    StationController,
    UnknownHoldReason,
    UnknownWorker,
    WorkerRequired,
)

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"

_STATUS: dict[type, int] = {
    TokenInvalid: 401,
    InvalidPassword: 401,
    PasswordChangeRequired: 403,
    Locked: 429,
    WeakPassword: 422,
    NotFound: 404,
    InvalidTransition: 409,
    NothingToUndo: 409,
    HoldActive: 409,
    ShiftAlreadyOpen: 409,
    NoActiveShift: 409,
    RecoveryPending: 409,
    SettingsLocked: 409,
    ShiftEnded: 409,
    InvalidProduct: 422,
    UnknownHoldReason: 422,
    HoldReasonRequired: 422,
    WorkerRequired: 422,
    UnknownWorker: 422,
    ManagedByLine: 409,
    Forbidden: 403,
    UnknownLine: 404,
    UnknownStation: 404,
    InvalidLine: 422,
    InvalidConfig: 422,
    InvalidPairingCode: 422,
    StationAuthFailed: 401,
    SyncError: 502,
    linefile.LineFileError: 422,
    PlanChanged: 409,
    StationNotChosen: 409,
}


class WindowBridge:
    """Always-on-top handshake between the UI (pin button) and the desktop window client.

    The backend runs headless as a system service and cannot touch the window. The window client
    (pywebview / chromium + wmctrl) POSTs a heartbeat /api/v1/window/client {supported, on_top}
    every ~1 s and receives the desired state in the reply. In a plain browser no client reports in,
    so `supported` stays false and the UI explains why the pin button is disabled.
    """

    FRESH_S = 5.0

    def __init__(self, clock: Any) -> None:
        self._clock = clock
        self.desired = False
        self.mode = "compact"  # UI density the user chose; the window client resizes the window to fit
        self.positions = 1
        self._client_supported = False
        self._seen = -1e9

    def heartbeat(self, supported: bool, on_top: bool) -> dict:
        self._client_supported = bool(supported)
        self._seen = self._clock.now().mono
        return {"desired": self.desired, "mode": self.mode, "positions": self.positions}

    @property
    def supported(self) -> bool:
        return self._client_supported and (self._clock.now().mono - self._seen) <= self.FRESH_S

    @property
    def client_active(self) -> bool:
        """A desktop window client reported in recently (it resizes the window itself)."""
        return (self._clock.now().mono - self._seen) <= self.FRESH_S


# ---------------------------------------------------------------- bodies ----
class StartShiftBody(BaseModel):
    profile_id: int | None = None
    workers: dict[str, str] = {}  # position id -> worker code picked from that position's roster


class WorkerBody(BaseModel):
    position_id: str = Field(min_length=1, max_length=16)
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=80)


class StartPositionBody(BaseModel):
    product_code: str


class HoldEndBody(BaseModel):
    reason: str = ""
    note: str = ""


class LoginBody(BaseModel):
    password: str


class PasswordBody(BaseModel):
    old: str
    new: str


class ProductBody(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=80)
    target_tact_s: float = Field(gt=0, le=36000)


class ProfileBody(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1, max_length=60)
    start_time: str | None = None
    end_time: str | None = None
    breaks: list[list[str]] = []


class ManualBody(BaseModel):
    restart_cycle: bool = False


class SignalsBody(BaseModel):
    source: str | None = None
    gpio: dict[str, Any] | None = None
    evdev: dict[str, Any] | None = None
    serial: dict[str, Any] | None = None


class SignalTestBody(BaseModel):
    on: bool


class SignalBody(BaseModel):
    channel: str


class SimBody(BaseModel):
    action: str  # start | stop


class PinBody(BaseModel):
    on_top: bool


class PairLineBody(BaseModel):
    hub_url: str
    code: str


class ChangeWorkerBody(BaseModel):
    worker_code: str


class WindowModeBody(BaseModel):
    mode: str  # compact | full
    positions: int = 1


class WindowClientBody(BaseModel):
    supported: bool
    on_top: bool = False


def _profile_dict(p: ShiftProfile) -> dict:
    return {
        "id": p.profile_id,
        "name": p.name,
        "start_time": p.start_time.strftime("%H:%M") if p.start_time else None,
        "end_time": p.end_time.strftime("%H:%M") if p.end_time else None,
        "breaks": [[w.start.strftime("%H:%M"), w.end.strftime("%H:%M")] for w in p.breaks],
    }


def _profile_from_body(b: ProfileBody) -> ShiftProfile:
    breaks = tuple(BreakWindow(parse_hhmm(x[0]), parse_hhmm(x[1])) for x in b.breaks)
    if len(breaks) > 3:
        raise ValueError("at most 3 break windows per shift profile")
    start: dtime | None = parse_hhmm(b.start_time) if b.start_time else None
    end: dtime | None = parse_hhmm(b.end_time) if b.end_time else None
    return ShiftProfile(b.name.strip(), breaks, start, end, b.id)


class Hub:
    """Fan-out of state snapshots to every connected WebSocket."""

    def __init__(self, ctrl: StationController) -> None:
        self.ctrl = ctrl
        self.clients: set[WebSocket] = set()
        self._wake = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self.ctrl.subscribe(self._on_change)

    def _on_change(self) -> None:  # called from any thread
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._wake.set)

    async def pump(self) -> None:
        """Send a snapshot on every change and at least every 0.5 s (clocks keep moving)."""
        while True:
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            if self.clients:
                msg = {"type": "state", "data": self.ctrl.snapshot()}
                for ws in list(self.clients):
                    try:
                        await ws.send_json(msg)
                    except Exception:
                        self.clients.discard(ws)
            await asyncio.sleep(0.1)  # coalesce bursts (e.g. noise chatter) to <= 10 msgs/s


def create_app(
    settings: Settings,
    ctrl: StationController,
    auth: AdminAuth,
    source: Any = None,
    sim: Any = None,
    autostart_sim: bool = False,
    signals: SignalHost | None = None,
    line_hub: tuple[HubStore, HubAuth, HubService] | None = None,
    sync: LineSync | None = None,
) -> FastAPI:
    hub = Hub(ctrl)
    window = WindowBridge(ctrl.clock)
    if signals is None and source is not None:
        signals = SignalHost(ctrl.clock, ctrl.handle_signal, source=source)
    host = signals

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        hub.bind(asyncio.get_running_loop())
        tasks = [asyncio.create_task(hub.pump())]

        async def beat() -> None:
            while True:
                await asyncio.sleep(settings.heartbeat_s)
                try:
                    ctrl.heartbeat()
                except Exception:
                    log.exception("heartbeat failed")

        tasks.append(asyncio.create_task(beat()))
        if host is not None:
            host.start()
        if sim is not None and autostart_sim:
            sim.start()
        if sync is not None:
            sync.start_if_paired()
        try:
            yield
        finally:
            if sync is not None:
                sync.stop()
            for t in tasks:
                t.cancel()
            if sim is not None:
                sim.stop()
            if host is not None:
                host.stop()

    app = FastAPI(title="Tact Monitor", version="0.2.0", lifespan=lifespan)

    # ------------------------------------------------------------ errors ----
    @app.exception_handler(TactError)
    async def _tact_error(_: Request, exc: TactError) -> JSONResponse:
        status = next((s for t, s in _STATUS.items() if isinstance(exc, t)), 400)
        body: dict[str, Any] = {"error": exc.code, "message": str(exc)}
        if isinstance(exc, linefile.LineFileError):
            body["issues"] = [i.to_dict() for i in exc.issues]
        if isinstance(exc, InvalidPassword):
            body["attempts_left"] = exc.attempts_left
        if isinstance(exc, Locked):
            body["retry_after_s"] = round(exc.retry_after_s, 1)
        return JSONResponse(body, status_code=status)

    @app.exception_handler(ConfigError)
    async def _config_error(_: Request, exc: ConfigError) -> JSONResponse:
        return JSONResponse({"error": "invalid_setting", "message": str(exc)}, status_code=422)

    @app.exception_handler(KeyError)
    async def _key_error(_: Request, exc: KeyError) -> JSONResponse:
        return JSONResponse({"error": "not_found", "message": str(exc)}, status_code=404)

    @app.exception_handler(ValueError)
    async def _value_error(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"error": "invalid_value", "message": str(exc)}, status_code=422)

    def admin(x_admin_token: str | None = Header(default=None)) -> str:
        auth.check(x_admin_token)
        return x_admin_token or ""

    # ------------------------------------------------------ signal source ----
    def _signals_view() -> dict:
        cfg = settings.signals
        names = {p.position_id: p.name for p in settings.positions}
        hardware = host.status() if host is not None else {
            "type": "none", "running": False, "error": None, "levels": {},
            "test": {"active": False, "counts": {}, "last": {}}}
        return {
            "source": cfg.source, "gpio": cfg.gpio, "evdev": cfg.evdev, "serial": cfg.serial,
            "channels": [{"channel": ch, "position": pos, "position_name": names.get(pos, pos)}
                         for ch, pos in cfg.channel_map.items()],
            "reconfigurable": host is not None and host.reconfigurable,
            "suggested_pins": list(SUGGESTED_GPIO_PINS),
            "hardware": hardware,
        }

    @app.get("/api/v1/admin/signals")
    def get_signals(_: str = Depends(admin)) -> dict:
        return _signals_view()

    @app.put("/api/v1/admin/signals")
    def put_signals(body: SignalsBody, _: str = Depends(admin)) -> dict:
        if host is None or not host.reconfigurable:
            raise SettingsLocked("the signal source is fixed in this run")
        if ctrl.shift_is_open():
            raise SettingsLocked("end the current shift before changing the signal source")
        patch = body.model_dump(exclude_none=True)
        candidate = signals_from_patch(settings.signals, patch)  # ConfigError -> 422, nothing changed
        host.apply(candidate)  # SignalStartError -> previous source kept running
        ctrl.set_tunables({"signals": patch})  # persisted; applied again at every start-up
        return _signals_view()

    @app.post("/api/v1/admin/signals/test")
    def signals_test(body: SignalTestBody, _: str = Depends(admin)) -> dict:
        if host is None:
            raise NotFound("no signal source")
        if body.on:
            host.test_start()
        else:
            host.test_stop()
        return _signals_view()

    # ------------------------------------------------------- public (v1) ----
    @app.get("/api/v1/config")
    def get_config() -> dict:
        cfg = ctrl.public_config()
        cfg["suggested_profile_id"] = ctrl.suggest_profile_id()
        cfg["pin_supported"] = window.supported
        cfg["window_client"] = window.client_active
        cfg["pinned"] = window.desired
        cfg["admin_must_change"] = auth.must_change
        cfg["version"] = __version__
        return cfg

    @app.get("/api/v1/line/status")
    def line_status() -> dict:
        return ctrl.line_info()

    @app.post("/api/v1/positions/{pid}/worker")
    def position_worker(pid: str, body: ChangeWorkerBody) -> dict:
        """Shift hand-over: another worker takes this position (no password, recorded with the time)."""
        ctrl.change_worker(pid, body.worker_code)
        return {"ok": True}

    @app.get("/api/v1/state")
    def get_state() -> dict:
        return ctrl.snapshot()

    @app.get("/api/v1/positions/{pid}/chart")
    def get_chart(pid: str, limit: int | None = None) -> dict:
        return ctrl.chart(pid, limit)

    @app.get("/api/v1/products")
    def get_products() -> list[dict]:
        src = ctrl.repo.product_sources()
        return [{"code": p.code, "name": p.name, "target_tact_s": p.target_tact_s, "source": src.get(p.code, "local")}
                for p in ctrl.repo.list_products()]

    @app.get("/api/v1/profiles")
    def get_profiles() -> dict:
        src = ctrl.repo.profile_sources()
        return {"profiles": [{**_profile_dict(p), "source": src.get(p.name, "local")} for p in ctrl.repo.list_profiles()],
                "suggested_id": ctrl.suggest_profile_id()}

    @app.post("/api/v1/shift/start")
    def shift_start(body: StartShiftBody) -> dict:
        profile = ctrl.repo.get_profile(body.profile_id) if body.profile_id is not None else None
        if body.profile_id is not None and profile is None:
            raise NotFound("unknown profile")
        return {"shift_id": ctrl.start_shift(profile or ShiftProfile("Ca mặc định"), body.workers)}

    @app.get("/api/v1/workers")
    def get_workers(position_id: str | None = None) -> list[dict]:
        """Roster for the 'pick your name' list at shift start (code + full name only)."""
        return ctrl.list_workers(position_id)

    @app.post("/api/v1/shift/end")
    def shift_end() -> dict:
        return ctrl.end_shift()

    @app.post("/api/v1/recovery/resume")
    def recovery_resume() -> dict:
        ctrl.resume_shift()
        return {"ok": True}

    @app.post("/api/v1/recovery/discard")
    def recovery_discard() -> dict:
        return {"shift_id": ctrl.discard_recovered_shift()}

    @app.post("/api/v1/positions/{pid}/start")
    def position_start(pid: str, body: StartPositionBody) -> dict:
        ctrl.start_position(pid, body.product_code)
        return {"ok": True}

    @app.post("/api/v1/positions/{pid}/stop")
    def position_stop(pid: str) -> dict:
        ctrl.stop_position(pid)
        return {"ok": True}

    @app.post("/api/v1/positions/{pid}/hold/start")
    def hold_start(pid: str) -> dict:
        ctrl.start_hold(pid)
        return {"ok": True}

    @app.post("/api/v1/positions/{pid}/hold/end")
    def hold_end(pid: str, body: HoldEndBody) -> dict:
        ctrl.end_hold(pid, body.reason, body.note)
        return {"ok": True}

    @app.get("/api/v1/shifts/{shift_id}/summary")
    def get_summary(shift_id: str) -> dict:
        return ctrl.shift_summary(shift_id)

    @app.get("/api/v1/events")
    def get_events(after_seq: int = 0, limit: int = 500) -> dict:
        rows = ctrl.events_after(after_seq, min(limit, 2000))
        return {"station_id": settings.station_id, "events": rows,
                "next_after_seq": rows[-1]["seq"] if rows else after_seq}

    @app.post("/api/v1/window/pin")
    def window_pin(body: PinBody) -> Any:
        if not window.supported:
            return JSONResponse({"error": "pin_unsupported", "message": "always-on-top not available"}, status_code=501)
        window.desired = body.on_top
        return {"on_top": window.desired}

    @app.post("/api/v1/window/mode")
    def window_mode(body: WindowModeBody) -> dict:
        """The UI density changed: remember it so the desktop window client can resize its window."""
        if body.mode not in ("compact", "full"):
            raise ValueError("mode must be 'compact' or 'full'")
        window.mode, window.positions = body.mode, max(1, min(body.positions, 4))
        return {"mode": window.mode}

    @app.post("/api/v1/window/client")
    def window_client(body: WindowClientBody) -> dict:
        """Heartbeat from the desktop window client; the reply carries the desired pin state."""
        return window.heartbeat(body.supported, body.on_top)

    # -------------------------------------------------------------- admin ----
    @app.post("/api/v1/admin/login")
    def admin_login(body: LoginBody) -> dict:
        return auth.login(body.password)

    @app.post("/api/v1/admin/logout")
    def admin_logout(x_admin_token: str | None = Header(default=None)) -> dict:
        if x_admin_token:
            auth.logout(x_admin_token)
        return {"ok": True}

    @app.post("/api/v1/admin/password")
    def admin_password(body: PasswordBody, x_admin_token: str | None = Header(default=None)) -> dict:
        auth.change_password(x_admin_token, body.old, body.new)
        return {"ok": True}

    @app.get("/api/v1/admin/session")
    def admin_session(_: str = Depends(admin)) -> dict:
        return {"ok": True, "idle_s": settings.admin_idle_s}

    @app.get("/api/v1/admin/settings")
    def admin_get_settings(_: str = Depends(admin)) -> dict:
        return ctrl.get_tunables()

    @app.put("/api/v1/admin/settings")
    def admin_put_settings(patch: dict, _: str = Depends(admin)) -> dict:
        result = ctrl.set_tunables(patch)
        if host is not None and host.reconfigurable and "channel_map" in patch:
            try:  # the channels changed: the running source must listen to the new set
                host.apply(settings.signals)
            except SignalStartError as exc:  # saved; the signals tab shows the error and fixes the pin
                log.warning("positions saved, but the signal source did not follow: %s", exc)
        return result

    @app.post("/api/v1/admin/products")
    def admin_product(body: ProductBody, _: str = Depends(admin)) -> dict:
        spec = ProductSpec(body.code.strip(), body.name.strip(), body.target_tact_s)
        with ctrl.repo.transaction():
            ctrl.repo.upsert_product(spec, ctrl.clock.now().utc)
        return {"ok": True}

    @app.delete("/api/v1/admin/products/{code}")
    def admin_product_delete(code: str, _: str = Depends(admin)) -> dict:
        with ctrl.repo.transaction():
            ctrl.repo.deactivate_product(code, ctrl.clock.now().utc)
        return {"ok": True}

    @app.post("/api/v1/admin/profiles")
    def admin_profile(body: ProfileBody, _: str = Depends(admin)) -> dict:
        profile = _profile_from_body(body)
        with ctrl.repo.transaction():
            pid = ctrl.repo.save_profile(profile)
        return {"id": pid}

    @app.delete("/api/v1/admin/profiles/{profile_id}")
    def admin_profile_delete(profile_id: int, _: str = Depends(admin)) -> dict:
        with ctrl.repo.transaction():
            ctrl.repo.deactivate_profile(profile_id)
        return {"ok": True}

    @app.post("/api/v1/admin/line/pair")
    def admin_line_pair(body: PairLineBody, _: str = Depends(admin)) -> dict:
        if sync is None:
            raise NotFound("line sync is not available")
        res = sync.pair(body.hub_url, body.code)
        return {"line_id": res["line_id"], "order": res["order"], "info": ctrl.line_info()}

    @app.post("/api/v1/admin/line/unpair")
    def admin_line_unpair(_: str = Depends(admin)) -> dict:
        if sync is not None:
            sync.unpair()
        return ctrl.line_info()

    @app.post("/api/v1/admin/workers")
    def admin_worker_add(body: WorkerBody, _: str = Depends(admin)) -> dict:
        if body.position_id not in {p.position_id for p in settings.positions}:
            raise NotFound(f"unknown position {body.position_id!r}")
        with ctrl.repo.transaction():
            ctrl.repo.add_worker(body.position_id, body.code.strip(), body.name.strip(), ctrl.clock.now().utc)
        return {"ok": True}

    @app.delete("/api/v1/admin/workers/{position_id}/{code}")
    def admin_worker_delete(position_id: str, code: str, _: str = Depends(admin)) -> dict:
        with ctrl.repo.transaction():
            ctrl.repo.deactivate_worker(position_id, code, ctrl.clock.now().utc)
        return {"ok": True}

    @app.post("/api/v1/admin/positions/{pid}/undo")
    def admin_undo(pid: str, _: str = Depends(admin)) -> dict:
        ctrl.undo_last(pid)
        return {"ok": True}

    @app.post("/api/v1/admin/positions/{pid}/manual-add")
    def admin_manual(pid: str, body: ManualBody, _: str = Depends(admin)) -> dict:
        ctrl.manual_add(pid, body.restart_cycle)
        return {"ok": True}

    @app.get("/api/v1/admin/shifts")
    def admin_shifts(limit: int = 50, _: str = Depends(admin)) -> list[dict]:
        return ctrl.list_shifts(limit)

    @app.get("/api/v1/admin/shifts/{shift_id}/csv/{kind}")
    def admin_csv(shift_id: str, kind: str, _: str = Depends(admin)) -> FileResponse:
        if kind not in ("cycles", "summary"):
            raise NotFound("kind must be cycles or summary")
        files = ctrl.export_shift(shift_id)
        f = next(p for p in files if p.name.endswith(f"_{kind}.csv"))
        return FileResponse(f, media_type="text/csv", filename=f.name)

    # --------------------------------------------------------- line file ----
    # The body is the xlsx file itself (no multipart). The apply sends the same bytes plus the digest of the preview.
    @app.post("/api/v1/admin/linefile/preview")
    def linefile_preview(station: str | None = None, data: bytes = Body(media_type="application/octet-stream"),
                         _: str = Depends(admin)) -> dict:
        doc, warnings = linefile.load(data)
        stations = [{"key": s.key, "name": s.name, "positions": len(s.positions)} for s in doc.stations or []]
        return {"stations": stations, "warnings": [w.to_dict() for w in warnings],
                "plan": ctrl.preview_line_file(doc, station or None).to_dict()}

    @app.post("/api/v1/admin/linefile/apply")
    def linefile_apply(digest: str, station: str | None = None,
                       data: bytes = Body(media_type="application/octet-stream"), _: str = Depends(admin)) -> dict:
        doc, _warnings = linefile.load(data)
        plan = ctrl.apply_line_file(doc, station or None, digest)
        return {"plan": plan.to_dict(), "signal_error": _follow_signals(plan)}

    def _follow_signals(plan) -> str | None:
        """The new wiring replaces the running source; if it cannot start, the old one keeps running."""
        if host is not None and host.reconfigurable and "channel_map" in plan.tunables:
            try:
                host.apply(settings.signals)
            except SignalStartError as exc:
                log.warning("settings applied, but the signal source did not follow: %s", exc)
                return str(exc)
        return None

    # change the station of this machine to another one of the line file kept here
    @app.get("/api/v1/admin/linefile/stations")
    def linefile_stations(_: str = Depends(admin)) -> dict:
        return ctrl.line_stations()

    @app.post("/api/v1/admin/linefile/station/preview")
    def linefile_station_preview(station: str, _: str = Depends(admin)) -> dict:
        return {"plan": ctrl.preview_station_change(station).to_dict()}

    @app.post("/api/v1/admin/linefile/station/apply")
    def linefile_station_apply(station: str, digest: str, _: str = Depends(admin)) -> dict:
        plan = ctrl.apply_station_change(station, digest)
        return {"plan": plan.to_dict(), "signal_error": _follow_signals(plan)}

    @app.get("/api/v1/admin/linefile/export")
    def linefile_export(_: str = Depends(admin)) -> Response:
        return xlsx_response(linefile.write(ctrl.export_line_doc()), "day-chuyen.xlsx")

    @app.get("/api/v1/admin/linefile/template")
    def linefile_template(_: str = Depends(admin)) -> Response:
        return xlsx_response(linefile.write(sample()), "mau-day-chuyen.xlsx")

    # ---------------------------------------------------------------- dev ----
    if settings.dev_mode:

        @app.post("/api/dev/signal")
        def dev_signal(body: SignalBody) -> dict:
            current = host.source if host is not None else None
            if current is None or not hasattr(current, "trigger"):
                raise NotFound("no simulated source")
            current.trigger(body.channel)
            return {"ok": True}

        @app.get("/api/dev/sim")
        def dev_sim_state() -> dict:
            return {"available": sim is not None, "running": bool(sim and sim.running),
                    "stats": sim.stats if sim else {}}

        @app.post("/api/dev/sim")
        def dev_sim(body: SimBody) -> dict:
            if sim is None:
                raise NotFound("simulator not available")
            sim.start() if body.action == "start" else sim.stop()
            return {"running": sim.running}

    # ---------------------------------------------------------- websocket ----
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        hub.clients.add(ws)
        try:
            await ws.send_json({"type": "state", "data": ctrl.snapshot()})
            while True:
                await ws.receive_text()  # clients send nothing; this detects disconnects
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(ws)

    if line_hub is not None:
        from ..hub.api import build_router

        app.include_router(build_router(*line_hub))

    app.mount("/", _RevalidatedStatic(directory=STATIC_DIR, html=True), name="static")
    return app


class _RevalidatedStatic(StaticFiles):
    """The browser may keep the files but must ask again each time (a cheap 304 on the same machine).

    Without it Chromium reuses a script for minutes (heuristic freshness), so after an update the window could run
    the old screen on the new program."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response
