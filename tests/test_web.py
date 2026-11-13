"""HTTP/WebSocket API tests (FastAPI TestClient) on a fake clock."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tactmon.core.clock import FakeClock
from tactmon.core.models import ProductSpec
from tactmon.service.auth import AdminAuth, DEFAULT_PASSWORD
from tactmon.service.controller import StationController
from tactmon.signals import SimulatedSource
from tactmon.storage.repository import Repository
from tactmon.web.app import create_app

from conftest import local
from test_controller import make_settings


def make_client(tmp_path, dev_mode=True):
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path)
    settings.dev_mode = dev_mode
    repo = Repository(settings.db_path)
    ctrl = StationController(settings, repo, clock)
    auth = AdminAuth(repo, clock, settings)
    source = SimulatedSource(clock)
    repo.upsert_product(ProductSpec("A", "Sản phẩm A", 30), clock.now().utc)
    app = create_app(settings, ctrl, auth, source=source)
    return TestClient(app), clock, ctrl, repo


@pytest.fixture
def web(tmp_path):
    client, clock, ctrl, repo = make_client(tmp_path)
    with client:  # runs the lifespan: starts the signal source
        yield client, clock, ctrl
    repo.close()


def admin_login(client, password=DEFAULT_PASSWORD):
    r = client.post("/api/v1/admin/login", json={"password": password})
    return r


def test_worker_flow_needs_no_password(web):
    c, clock, _ = web
    assert c.get("/api/v1/config").json()["positions"][0]["id"] == "p1"
    assert c.post("/api/v1/shift/start", json={"profile_id": None}).status_code == 200
    assert c.post("/api/v1/positions/p1/start", json={"product_code": "A"}).status_code == 200
    clock.advance(30)
    assert c.post("/api/dev/signal", json={"channel": "ch1"}).status_code == 200
    p = c.get("/api/v1/state").json()["positions"][0]
    assert p["actual_qty"] == 1 and p["worker_cycle_s"] == 30
    ch = c.get("/api/v1/positions/p1/chart").json()
    assert len(ch["points"]) == 1 and ch["points"][0]["floor_s"] == 9 and ch["points"][0]["ceiling_s"] == 60
    ev = c.get("/api/v1/events?after_seq=0").json()
    assert ev["station_id"] == "station-01" and ev["events"][0]["kind"] == "normal" and ev["next_after_seq"] == ev["events"][-1]["seq"]


def test_hold_end_requires_cause_over_http(web):
    c, clock, _ = web
    c.post("/api/v1/shift/start", json={})
    c.post("/api/v1/positions/p1/start", json={"product_code": "A"})
    assert c.post("/api/v1/positions/p1/hold/start").status_code == 200
    assert c.post("/api/v1/positions/p1/stop").json()["error"] == "hold_active"
    r = c.post("/api/v1/positions/p1/hold/end", json={"reason": "", "note": ""})
    assert r.status_code == 422 and r.json()["error"] == "hold_reason_required"
    r = c.post("/api/v1/positions/p1/hold/end", json={"reason": "other", "note": ""})
    assert r.status_code == 422
    assert c.post("/api/v1/positions/p1/hold/end", json={"reason": "other", "note": "kẹt băng tải"}).status_code == 200


def test_error_codes_and_unknown_things(web):
    c, _, _ = web
    assert c.post("/api/v1/positions/p1/start", json={"product_code": "A"}).json()["error"] == "no_active_shift"
    c.post("/api/v1/shift/start", json={})
    assert c.post("/api/v1/shift/start", json={}).status_code == 409
    assert c.post("/api/v1/positions/zz/start", json={"product_code": "A"}).status_code == 404
    assert c.post("/api/v1/positions/p1/start", json={"product_code": "NOPE"}).json()["error"] == "invalid_product"
    assert c.get("/api/v1/shifts/unknown/summary").status_code == 404
    assert c.post("/api/v1/window/pin", json={"on_top": True}).status_code == 501


def test_admin_endpoints_reject_missing_or_forged_token(web):
    c, _, _ = web
    for method, path in [("get", "/api/v1/admin/settings"), ("get", "/api/v1/admin/shifts"),
                         ("post", "/api/v1/admin/positions/p1/undo"), ("delete", "/api/v1/admin/products/A")]:
        r = getattr(c, method)(path)
        assert r.status_code == 401 and r.json()["error"] == "token_invalid", path
        r = getattr(c, method)(path, headers={"X-Admin-Token": "forged"})
        assert r.status_code == 401, path


def test_first_login_forces_password_change_then_unlocks(web):
    c, clock, _ = web
    tok = admin_login(c).json()
    assert tok["must_change"] is True
    h = {"X-Admin-Token": tok["token"]}
    r = c.get("/api/v1/admin/settings", headers=h)
    assert r.status_code == 403 and r.json()["error"] == "password_change_required"
    assert c.post("/api/v1/admin/password", headers=h, json={"old": DEFAULT_PASSWORD, "new": "abc"}).status_code == 422
    assert c.post("/api/v1/admin/password", headers=h, json={"old": DEFAULT_PASSWORD, "new": "matkhau-moi"}).status_code == 200
    r = c.put("/api/v1/admin/settings", headers=h, json={"limits": {"floor_pct": 20, "ceiling_pct": 250}})
    assert r.status_code == 200 and r.json()["limits"]["ceiling_pct"] == 250
    assert c.get("/api/v1/config").json()["limits"]["floor_pct"] == 20
    r = c.put("/api/v1/admin/settings", headers=h, json={"limits": {"floor_pct": 400}})
    assert r.status_code == 422 and r.json()["error"] == "invalid_setting"
    clock.advance(121)  # unlock expires without activity
    assert c.get("/api/v1/admin/settings", headers=h).status_code == 401


def test_lockout_after_five_wrong_passwords_over_http(web):
    c, clock, _ = web
    codes = [admin_login(c, "sai").status_code for _ in range(5)]
    assert codes == [401, 401, 401, 401, 429]
    r = admin_login(c)  # right password, still locked
    assert r.status_code == 429 and r.json()["retry_after_s"] > 0
    clock.advance(31)
    assert admin_login(c).status_code == 200


def test_manager_can_undo_manual_add_and_manage_catalogue(web):
    c, clock, _ = web
    tok = admin_login(c).json()["token"]
    h = {"X-Admin-Token": tok}
    c.post("/api/v1/admin/password", headers=h, json={"old": DEFAULT_PASSWORD, "new": "matkhau-moi"})
    assert c.post("/api/v1/admin/products", headers=h, json={"code": "B", "name": "Sản phẩm B", "target_tact_s": 45}).status_code == 200
    assert {p["code"] for p in c.get("/api/v1/products").json()} == {"A", "B"}
    assert c.post("/api/v1/admin/products", headers=h, json={"code": "X", "name": "x", "target_tact_s": 0}).status_code == 422
    r = c.post("/api/v1/admin/profiles", headers=h, json={"name": "Đêm", "start_time": "22:00", "end_time": "06:00", "breaks": [["23:30", "00:15"]]})
    pid = r.json()["id"]
    prof = c.get("/api/v1/profiles").json()["profiles"][0]
    assert prof["breaks"] == [["23:30", "00:15"]]
    too_many = {"name": "x", "breaks": [["01:00", "01:10"]] * 4}
    assert c.post("/api/v1/admin/profiles", headers=h, json=too_many).status_code == 422
    c.post("/api/v1/shift/start", json={"profile_id": pid})
    c.post("/api/v1/positions/p1/start", json={"product_code": "A"})
    assert c.post("/api/v1/admin/positions/p1/manual-add", headers=h, json={}).status_code == 200
    assert c.get("/api/v1/state").json()["positions"][0]["actual_qty"] == 1
    assert c.post("/api/v1/admin/positions/p1/undo", headers=h).status_code == 200
    assert c.post("/api/v1/admin/positions/p1/undo", headers=h).json()["error"] == "nothing_to_undo"
    end = c.post("/api/v1/shift/end").json()
    csv = c.get(f"/api/v1/admin/shifts/{end['shift_id']}/csv/cycles", headers=h)
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    assert len(c.get("/api/v1/admin/shifts", headers=h).json()) == 1
    s = c.get(f"/api/v1/shifts/{end['shift_id']}/summary").json()
    assert s["message"]["text"] and s["positions"][0]["actual_qty"] == 0


def test_websocket_pushes_state_on_change(web):
    c, clock, _ = web
    with c.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        assert first["type"] == "state" and first["data"]["shift"] is None
        c.post("/api/v1/shift/start", json={})
        for _ in range(10):  # the hub coalesces; wait for the update that carries the shift
            msg = ws.receive_json()
            if msg["data"]["shift"]:
                break
        assert msg["data"]["shift"]["profile_name"] == "Ca mặc định"


def test_dev_endpoints_absent_outside_dev_mode(tmp_path):
    client, _, _, repo = make_client(tmp_path, dev_mode=False)
    with client:
        assert client.post("/api/dev/signal", json={"channel": "ch1"}).status_code in (404, 405)
    repo.close()


def test_static_ui_is_served(web):
    c, _, _ = web
    r = c.get("/")
    assert r.status_code == 200 and "app.js" in r.text
    assert c.get("/strings.vi.js").status_code == 200
