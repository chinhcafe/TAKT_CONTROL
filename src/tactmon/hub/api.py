"""REST routes of the line hub (mounted by web/app.py when settings.hub.enabled).

Station-facing (secret token):  POST /pair, POST /ingest, GET /config
Leader-facing  (X-Hub-Token):   login, lines, line config, pairing codes, stations, reports, users
Permission is checked on the server for every call: an admin sees every line, a leader only the lines assigned to them.
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Header
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from .. import linefile
from ..linefile.sample import sample
from ..web.xlsx_response import XLSX, xlsx_response
from . import linefile as linefile_hub
from .auth import HubAuth
from .service import HubService
from .store import HubStore


class PairBody(BaseModel):
    code: str
    station_id: str
    station_name: str = ""


class IngestBody(BaseModel):
    rows: list[dict] = []
    status: dict | None = None
    sent_utc: str | None = None
    station_name: str | None = None


class LoginBody(BaseModel):
    username: str
    password: str


class PasswordBody(BaseModel):
    old: str
    new: str


class LineBody(BaseModel):
    id: str
    name: str
    mode: str = "flow"


class LineUpdateBody(BaseModel):
    name: str | None = None
    mode: str | None = None
    current_product: str | None = None
    clear_product: bool = False


class PairingBody(BaseModel):
    station_order: int = Field(default=1, ge=1, le=99)


class StationUpdateBody(BaseModel):
    order: int | None = Field(default=None, ge=1, le=99)
    name: str | None = None


class UserBody(BaseModel):
    username: str
    password: str
    role: str = "leader"
    display_name: str = ""
    lines: list[str] = []


def build_router(store: HubStore, auth: HubAuth, service: HubService) -> APIRouter:
    r = APIRouter(prefix="/api/v1/hub")

    def station(x_station_id: str | None, x_station_token: str | None) -> dict:
        return store.authenticate_station(x_station_id or "", x_station_token or "")

    # ----------------------------------------------------------- stations ----
    @r.post("/pair")
    def pair(body: PairBody) -> dict:
        res = store.pair_station(body.code, body.station_id, body.station_name or body.station_id)
        return {**res, "config": store.station_config(res["line_id"])}

    @r.post("/ingest")
    def ingest(body: IngestBody, x_station_id: str | None = Header(default=None),
               x_station_token: str | None = Header(default=None)) -> dict:
        st = station(x_station_id, x_station_token)
        top = store.ingest(st["station_id"], body.rows)
        if body.station_name and body.station_name != st["station_name"]:
            store.update_station(st["station_id"], name=body.station_name)
        store.touch_station(st["station_id"], body.status, body.sent_utc)
        cfg = store.get_line(st["line_id"])
        return {"ack_seq": top, "config_version": cfg["config_version"], "current_product": cfg["current_product"]}

    @r.get("/config")
    def config(x_station_id: str | None = Header(default=None), x_station_token: str | None = Header(default=None)) -> dict:
        return store.station_config(station(x_station_id, x_station_token)["line_id"])

    # ------------------------------------------------------------- accounts --
    @r.post("/login")
    def login(body: LoginBody) -> dict:
        return auth.login(body.username, body.password)

    @r.post("/logout")
    def logout(x_hub_token: str | None = Header(default=None)) -> dict:
        auth.logout(x_hub_token or "")
        return {"ok": True}

    @r.post("/password")
    def password(body: PasswordBody, x_hub_token: str | None = Header(default=None)) -> dict:
        auth.change_password(x_hub_token, body.old, body.new)
        return {"ok": True}

    @r.get("/me")
    def me(x_hub_token: str | None = Header(default=None)) -> dict:
        who = auth.check(x_hub_token)
        return {**who, "lines": store.user_lines(who["username"])}

    @r.get("/users")
    def users(x_hub_token: str | None = Header(default=None)) -> list[dict]:
        auth.check(x_hub_token, admin_only=True)
        return store.list_users()

    @r.post("/users")
    def user_save(body: UserBody, x_hub_token: str | None = Header(default=None)) -> dict:
        auth.check(x_hub_token, admin_only=True)
        for lid in body.lines:
            store.get_line(lid)
        store.create_user(body.username, body.password, body.role, body.display_name, body.lines)
        return {"ok": True}

    @r.delete("/users/{username}")
    def user_delete(username: str, x_hub_token: str | None = Header(default=None)) -> dict:
        who = auth.check(x_hub_token, admin_only=True)
        if username == who["username"]:
            raise ValueError("you cannot remove your own account")
        store.deactivate_user(username)
        return {"ok": True}

    # ---------------------------------------------------------------- lines ---
    @r.get("/lines")
    def lines(x_hub_token: str | None = Header(default=None)) -> list[dict]:
        who = auth.check(x_hub_token)
        out = []
        for ln in store.list_lines(auth.visible_lines(who)):
            out.append({"id": ln["id"], "name": ln["name"], "mode": ln["mode"], "current_product": ln["current_product"],
                        "version": ln["config_version"], "stations": service.stations_status(ln["id"])})
        return out

    @r.post("/lines")
    def line_create(body: LineBody, x_hub_token: str | None = Header(default=None)) -> dict:
        auth.check(x_hub_token, admin_only=True)
        store.create_line(body.id, body.name, body.mode)
        return {"ok": True}

    @r.get("/lines/{line_id}")
    def line_get(line_id: str, x_hub_token: str | None = Header(default=None)) -> dict:
        auth.check(x_hub_token, line_id)
        ln = store.get_line(line_id)
        return {**ln, "stations": service.stations_status(line_id)}

    @r.put("/lines/{line_id}")
    def line_update(line_id: str, body: LineUpdateBody, x_hub_token: str | None = Header(default=None)) -> dict:
        auth.check(x_hub_token, line_id)
        v = store.update_line(line_id, body.name, body.mode, body.current_product, body.clear_product)
        return {"version": v}

    @r.put("/lines/{line_id}/config")
    def line_config(line_id: str, patch: dict, x_hub_token: str | None = Header(default=None)) -> dict:
        auth.check(x_hub_token, line_id)
        return {"version": store.set_config(line_id, patch)}

    # ------------------------------------------------------------ line file --
    # /linefile/*: the line named in the file (a new one can be created, admin only).
    # /lines/{line_id}/linefile/*: into the line chosen on screen.
    def file_target(doc, line_id: str | None, token: str | None) -> str:
        who = auth.check(token)
        target = linefile_hub.target_line(doc, line_id)
        exists = any(ln["id"] == target for ln in store.list_lines())
        auth.check(token, target if exists else None, admin_only=not exists)
        return target

    def file_preview(line_id: str | None, data: bytes, token: str | None) -> dict:
        auth.check(token)  # no parsing for strangers
        doc, warnings = linefile.load(data)
        target = file_target(doc, line_id, token)
        plan, create = linefile_hub.preview(store, doc, target)
        return {"stations": [], "needs_station": False, "warnings": [w.to_dict() for w in warnings],
                "line_id": target, "creates_line": create, "plan": plan.to_dict()}

    def file_apply(line_id: str | None, data: bytes, digest: str, token: str | None) -> dict:
        auth.check(token)
        doc, _warnings = linefile.load(data)
        target = file_target(doc, line_id, token)
        return {"line_id": target, "plan": linefile_hub.apply(store, doc, target, digest).to_dict(), "signal_error": None}

    @r.post("/linefile/preview")
    def file_preview_any(data: bytes = Body(media_type=XLSX), x_hub_token: str | None = Header(default=None)) -> dict:
        return file_preview(None, data, x_hub_token)

    @r.post("/linefile/apply")
    def file_apply_any(digest: str, data: bytes = Body(media_type=XLSX),
                       x_hub_token: str | None = Header(default=None)) -> dict:
        return file_apply(None, data, digest, x_hub_token)

    @r.get("/linefile/template")
    def file_template_any(x_hub_token: str | None = Header(default=None)) -> Response:
        auth.check(x_hub_token)
        return xlsx_response(linefile.write(sample()), "mau-day-chuyen.xlsx")

    @r.post("/lines/{line_id}/linefile/preview")
    def file_preview_line(line_id: str, data: bytes = Body(media_type=XLSX),
                          x_hub_token: str | None = Header(default=None)) -> dict:
        return file_preview(line_id, data, x_hub_token)

    @r.post("/lines/{line_id}/linefile/apply")
    def file_apply_line(line_id: str, digest: str, data: bytes = Body(media_type=XLSX),
                        x_hub_token: str | None = Header(default=None)) -> dict:
        return file_apply(line_id, data, digest, x_hub_token)

    @r.get("/lines/{line_id}/linefile/export")
    def file_export_line(line_id: str, x_hub_token: str | None = Header(default=None)) -> Response:
        auth.check(x_hub_token, line_id)
        return xlsx_response(linefile.write(linefile_hub.export(store, line_id)), f"day-chuyen-{line_id}.xlsx")

    @r.get("/lines/{line_id}/linefile/template")
    def file_template_line(line_id: str, x_hub_token: str | None = Header(default=None)) -> Response:
        auth.check(x_hub_token, line_id)
        return xlsx_response(linefile.write(sample()), "mau-day-chuyen.xlsx")

    @r.post("/lines/{line_id}/pairing")
    def pairing(line_id: str, body: PairingBody, x_hub_token: str | None = Header(default=None)) -> dict:
        auth.check(x_hub_token, line_id)
        return store.create_pairing(line_id, body.station_order)

    @r.put("/stations/{station_id}")
    def station_update(station_id: str, body: StationUpdateBody, x_hub_token: str | None = Header(default=None)) -> dict:
        auth.check(x_hub_token, store.get_station(station_id)["line_id"])
        store.update_station(station_id, body.order, body.name)
        return {"ok": True}

    @r.delete("/stations/{station_id}")
    def station_delete(station_id: str, x_hub_token: str | None = Header(default=None)) -> dict:
        auth.check(x_hub_token, store.get_station(station_id)["line_id"])
        store.remove_station(station_id)
        return {"ok": True}

    @r.get("/lines/{line_id}/report")
    def report(line_id: str, date: str | None = None, profile: str | None = None,
               x_hub_token: str | None = Header(default=None)) -> dict:
        auth.check(x_hub_token, line_id)
        return service.line_report(line_id, date, profile)

    @r.get("/lines/{line_id}/report.csv")
    def report_csv(line_id: str, date: str | None = None, profile: str | None = None,
                   x_hub_token: str | None = Header(default=None)) -> PlainTextResponse:
        auth.check(x_hub_token, line_id)
        text = service.report_csv(service.line_report(line_id, date, profile))
        return PlainTextResponse(text, media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="line_{line_id}_{date or "today"}.csv"'})

    return r
