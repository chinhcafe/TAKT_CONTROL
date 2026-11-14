"""Line hub: pairing, line settings, store-and-forward data push, permissions, line reports, shift hand-over.

Several stations and the hub run in one process on one shared fake clock; the stations talk to the hub through
a transport that calls the hub's FastAPI app directly (same HTTP contract as the real urllib transport).
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tactmon.config import Settings
from tactmon.core.clock import FakeClock
from tactmon.core.models import PositionConfig, ProductSpec, ShiftProfile
from tactmon.hub.auth import HubAuth
from tactmon.hub.service import HubService
from tactmon.hub.store import HubStore, InvalidConfig, InvalidLine
from tactmon.service.auth import AdminAuth
from tactmon.service.controller import ManagedByLine, StationController, UnknownWorker
from tactmon.service.sync import LineSync
from tactmon.signals import SimulatedSource
from tactmon.storage.repository import Repository
from tactmon.web.app import create_app

from conftest import local

HUB = "http://hub"
PROFILE = ShiftProfile("Ca test")


class Net:
    """Fake LAN: base url -> TestClient. `up=False` simulates a dead hub / cut cable."""

    def __init__(self) -> None:
        self.clients: dict[str, TestClient] = {}
        self.up = True
        self.calls = 0

    def __call__(self, method, base, path, body, headers):
        self.calls += 1
        if not self.up:
            raise OSError("network is down")
        r = self.clients[base].request(method, path, json=body, headers=headers)
        return r.status_code, (r.json() if r.content else None)


def make_settings(tmp: Path, station_id: str, name: str, hub: bool = False) -> Settings:
    s = Settings()
    s.station_id, s.station_name = station_id, name
    s.db_path, s.exports_dir = str(tmp / f"{station_id}.db"), str(tmp / f"{station_id}_x")
    s.require_worker = False
    s.positions = [PositionConfig("p1", "P1", 1.0)]
    s.signals.channel_map = {"ch1": "p1"}
    s.hub.enabled = hub
    return s


class Station:
    def __init__(self, tmp: Path, clock: FakeClock, net: Net, station_id: str, name: str):
        self.settings = make_settings(tmp, station_id, name)
        self.repo = Repository(self.settings.db_path)
        self.ctrl = StationController(self.settings, self.repo, clock)
        self.src = SimulatedSource(clock)
        self.src.start(self.ctrl.handle_signal)
        self.sync = LineSync(self.ctrl, net)
        self.clock = clock

    def signal(self):
        self.src.trigger("ch1")


@pytest.fixture
def lan(tmp_path):
    clock = FakeClock(local(8, 0))
    net = Net()
    settings = make_settings(tmp_path, "hubst", "Trạm hub", hub=True)
    repo = Repository(settings.db_path)
    ctrl = StationController(settings, repo, clock)
    store = HubStore(repo, clock)
    hauth = HubAuth(store, clock, settings)
    svc = HubService(store, settings, clock)
    app = create_app(settings, ctrl, AdminAuth(repo, clock, settings), line_hub=(store, hauth, svc),
                     sync=LineSync(ctrl, net))
    client = TestClient(app)
    net.clients[HUB] = client
    store.create_line("lap_a", "Dây chuyền lắp ráp A", "flow")
    store.create_line("lap_b", "Dây chuyền B", "independent")
    ns = type("L", (), {})()
    ns.clock, ns.net, ns.client, ns.store, ns.hauth, ns.svc, ns.tmp, ns.settings = clock, net, client, store, hauth, svc, tmp_path, settings
    ns.stations = []

    def station(station_id, name):
        st = Station(tmp_path, clock, net, station_id, name)
        ns.stations.append(st)
        return st

    ns.station = station
    yield ns
    for st in ns.stations:
        st.sync.stop()
        st.repo.close()
    repo.close()


def admin_token(lan) -> str:
    t = lan.client.post("/api/v1/hub/login", json={"username": "admin", "password": "admin"}).json()["token"]
    lan.client.post("/api/v1/hub/password", headers={"X-Hub-Token": t}, json={"old": "admin", "new": "hub-admin-1"})
    return t


def H(t):
    return {"X-Hub-Token": t}


LINE_CFG = {
    "products": [{"code": "SP-A", "name": "Sản phẩm A", "target_tact_s": 30}],
    "profiles": [{"name": "Ca sáng", "start_time": "06:00", "end_time": "14:00", "breaks": [["12:00", "12:30"]]}],
    "workers": [{"code": "NV1", "name": "Nguyễn Văn An"}, {"code": "NV2", "name": "Trần Thị Bình"}],
    "hold_reasons": [{"code": "equipment_failure", "label": "Hỏng thiết bị"}, {"code": "wait", "label": "Chờ việc"}],
    "limits": {"floor_pct": 25, "ceiling_pct": 180, "short_policy": "reject"},
}


def pair(lan, st: Station, line_id: str, order: int, token: str):
    code = lan.client.post(f"/api/v1/hub/lines/{line_id}/pairing", headers=H(token), json={"station_order": order}).json()["code"]
    return st.sync.pair(HUB, code)


# ------------------------------------------------------------- line config ---
def test_line_config_is_validated_and_versioned(lan):
    s = lan.store
    v0 = s.get_line("lap_a")["config_version"]
    v1 = s.set_config("lap_a", LINE_CFG)
    assert v1 > v0
    with pytest.raises(InvalidConfig):
        s.set_config("lap_a", {"products": [{"code": "X", "name": "x", "target_tact_s": 0}]})
    with pytest.raises(InvalidConfig):
        s.set_config("lap_a", {"profiles": [{"name": "p", "breaks": [["1:00", "1:10"]] * 4}]})
    with pytest.raises(InvalidConfig):
        s.set_config("lap_a", {"limits": {"floor_pct": 300, "ceiling_pct": 200}})
    with pytest.raises(InvalidConfig):
        s.set_config("lap_a", {"bogus": 1})
    with pytest.raises(InvalidConfig):
        s.update_line("lap_a", current_product="NOPE")
    s.update_line("lap_a", current_product="SP-A")
    with pytest.raises(InvalidConfig):  # the running product cannot vanish from the catalogue
        s.set_config("lap_a", {"products": []})
    with pytest.raises(InvalidLine):
        s.create_line("Bad Id", "x")
    assert s.station_config("lap_a")["line"]["current_product_name"] == "Sản phẩm A"


# --------------------------------------------------------------- pairing ---
def test_pairing_code_is_single_use_and_expires(lan):
    admin_token(lan)
    st = lan.station("st1", "Trạm 1")
    lan.store.set_config("lap_a", LINE_CFG)
    code = lan.store.create_pairing("lap_a", 1)["code"]
    with pytest.raises(Exception, match="pairing code"):
        st.sync.pair(HUB, "WRONG123")
    st.sync.pair(HUB, code)
    assert st.ctrl.line_info()["paired"] and st.ctrl.line_info()["line_id"] == "lap_a"
    other = lan.station("st2", "Trạm 2")
    with pytest.raises(Exception, match="pairing code"):
        other.sync.pair(HUB, code)  # already used
    old = lan.store.create_pairing("lap_a", 2)["code"]
    lan.clock.advance(16 * 60)
    with pytest.raises(Exception, match="pairing code"):
        other.sync.pair(HUB, old)  # expired after 15 minutes


def test_station_without_valid_token_is_rejected(lan):
    r = lan.client.post("/api/v1/hub/ingest", json={"rows": []}, headers={"X-Station-Id": "ghost", "X-Station-Token": "x"})
    assert r.status_code == 401 and r.json()["error"] == "station_auth_failed"
    assert lan.client.get("/api/v1/hub/config").status_code == 401


# ---------------------------------------------------- settings flow to stations ---
def test_line_settings_reach_the_station_and_lock_the_managed_ones(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    st = lan.station("st1", "Trạm 1")
    st.repo.upsert_product(ProductSpec("LOCAL", "Sản phẩm riêng", 50), lan.clock.now().utc)  # a local one must survive
    pair(lan, st, "lap_a", 1, t)

    assert st.repo.get_product("SP-A").target_tact_s == 30
    assert st.repo.get_product("LOCAL") is not None
    assert [p.name for p in st.repo.list_profiles() if p.name == "Ca sáng"]
    assert {w["code"] for w in st.ctrl.list_workers("p1")} == {"NV1", "NV2"}  # line roster valid on every position
    assert st.settings.line_name == "Dây chuyền lắp ráp A" and st.settings.limits.floor_pct == 25
    assert [r.code for r in st.settings.hold_reasons] == ["equipment_failure", "wait"]
    with pytest.raises(ManagedByLine):
        st.ctrl.set_tunables({"limits": {"floor_pct": 10}})
    st.ctrl.set_tunables({"chart_points": 90})  # local keys stay editable
    assert st.settings.chart_points == 90

    # the leader edits the line: the station follows on its next round, with no restart
    lan.store.set_config("lap_a", {"products": [{"code": "SP-A", "name": "Sản phẩm A", "target_tact_s": 28},
                                                {"code": "SP-B", "name": "Sản phẩm B", "target_tact_s": 45}]})
    lan.store.update_line("lap_a", current_product="SP-B")
    assert st.sync.run_once()
    assert st.repo.get_product("SP-A").target_tact_s == 28 and st.repo.get_product("SP-B") is not None
    assert st.ctrl.line_info()["current_product"] == "SP-B" and st.ctrl.line_info()["mode"] == "flow"
    lan.store.update_line("lap_a", clear_product=True)  # (the running product cannot be removed first)
    lan.store.set_config("lap_a", {"products": [{"code": "SP-A", "name": "Sản phẩm A", "target_tact_s": 28}]})
    assert st.sync.run_once()
    assert st.repo.get_product("SP-B") is None  # removed from the line catalogue
    assert st.repo.get_product("LOCAL") is not None  # local products are never touched

    # restart: the station comes back on the cached line config (hub not asked)
    st.repo.close()
    repo2 = Repository(st.settings.db_path)
    s2 = Settings()
    s2.__dict__.update({**st.settings.__dict__, "line_name": "Dây chuyền 1", "limits": Settings().limits})
    ctrl2 = StationController(s2, repo2, lan.clock)
    assert ctrl2.line_info()["paired"] and s2.limits.floor_pct == 25 and s2.line_name == "Dây chuyền lắp ráp A"
    repo2.close()
    st.repo = Repository(st.settings.db_path)


def test_unpair_keeps_the_values_but_frees_them(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    st = lan.station("st1", "Trạm 1")
    pair(lan, st, "lap_a", 1, t)
    st.sync.unpair()
    assert not st.ctrl.line_info()["paired"] and st.repo.sync_count() == 0
    st.ctrl.set_tunables({"limits": {"floor_pct": 12}})  # editable again
    assert st.settings.limits.floor_pct == 12 and st.repo.get_product("SP-A") is not None


# ------------------------------------------------------- store-and-forward ---
def run_shift(st: Station, product="SP-A", cycles=3, tact=30):
    st.ctrl.start_shift(PROFILE)
    st.ctrl.start_position("p1", product)
    for _ in range(cycles):
        st.clock.advance(tact)
        st.signal()


def test_data_is_pushed_acknowledged_and_idempotent(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    st = lan.station("st1", "Trạm 1")
    pair(lan, st, "lap_a", 1, t)
    run_shift(st, cycles=3)
    assert st.repo.sync_count() > 0
    assert st.sync.run_once()
    assert st.repo.sync_count() == 0  # acknowledged: the outbox is empty
    rows = lan.store.rows("st1", "events")
    assert len(rows) == 3 and all(r["worker_code"] is not None for r in rows)
    # the ack got lost: the same rows are sent again -> still exactly one copy of each
    batch = [{"seq": 1, "tbl": "events", "key": r["uuid"], "payload": r} for r in rows]
    lan.client.post("/api/v1/hub/ingest", json={"rows": batch},
                    headers={"X-Station-Id": "st1", "X-Station-Token": st.repo.get_meta("hub_token")})
    assert len(lan.store.rows("st1", "events")) == 3
    # rows that change later (a run that closes) are re-sent as the latest snapshot
    st.ctrl.end_shift()
    assert st.sync.run_once()
    runs = lan.store.rows("st1", "runs")
    assert len(runs) == 1 and runs[0]["effective_s"] == pytest.approx(90)
    assert lan.store.get_station("st1")["last_seen_utc"]


def test_hub_down_rows_wait_and_the_station_keeps_counting(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    st = lan.station("st1", "Trạm 1")
    pair(lan, st, "lap_a", 1, t)
    st.ctrl.start_shift(PROFILE)
    st.ctrl.start_position("p1", "SP-A")
    lan.net.up = False  # cable cut
    for _ in range(5):
        lan.clock.advance(30)
        st.signal()
    assert not st.sync.run_once()
    info = st.ctrl.line_info()
    assert info["connected"] is False and info["outbox"] >= 5 and info["error"]
    assert st.ctrl.snapshot()["positions"][0]["actual_qty"] == 5  # production is unaffected
    lan.net.up = True
    assert st.sync.run_once()
    assert st.ctrl.line_info()["outbox"] == 0 and len(lan.store.rows("st1", "events")) == 5


def test_rows_before_pairing_are_backfilled(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    st = lan.station("st1", "Trạm 1")
    st.ctrl.start_shift(PROFILE)
    st.repo.upsert_product(ProductSpec("SP-A", "Sản phẩm A", 30), lan.clock.now().utc)
    st.ctrl.start_position("p1", "SP-A")
    lan.clock.advance(30)
    st.signal()  # produced while still stand-alone
    pair(lan, st, "lap_a", 1, t)
    assert st.sync.run_once()
    assert len(lan.store.rows("st1", "events")) == 1 and len(lan.store.rows("st1", "shifts")) == 1


# ----------------------------------------------------------- permissions ---
def test_leaders_see_only_their_own_lines(lan):
    t = admin_token(lan)
    r = lan.client.post("/api/v1/hub/users", headers=H(t), json={"username": "leader1", "password": "tam-thoi-1", "lines": ["lap_a", "lap_b"]})
    assert r.status_code == 200
    lan.client.post("/api/v1/hub/users", headers=H(t), json={"username": "leader2", "password": "tam-thoi-2", "lines": ["lap_b"]})

    def login(u, p):
        tok = lan.client.post("/api/v1/hub/login", json={"username": u, "password": p}).json()["token"]
        lan.client.post("/api/v1/hub/password", headers=H(tok), json={"old": p, "new": p + "-moi"})
        return tok

    l1, l2 = login("leader1", "tam-thoi-1"), login("leader2", "tam-thoi-2")
    assert {x["id"] for x in lan.client.get("/api/v1/hub/lines", headers=H(l1)).json()} == {"lap_a", "lap_b"}
    assert [x["id"] for x in lan.client.get("/api/v1/hub/lines", headers=H(l2)).json()] == ["lap_b"]
    assert lan.client.get("/api/v1/hub/lines/lap_a", headers=H(l2)).status_code == 403
    assert lan.client.put("/api/v1/hub/lines/lap_a/config", headers=H(l2), json={"workers": []}).status_code == 403
    assert lan.client.post("/api/v1/hub/lines/lap_a/pairing", headers=H(l2), json={}).status_code == 403
    assert lan.client.get("/api/v1/hub/lines/lap_a/report", headers=H(l2)).status_code == 403
    assert lan.client.put("/api/v1/hub/lines/lap_b/config", headers=H(l2), json={"workers": []}).status_code == 200
    assert lan.client.post("/api/v1/hub/lines", headers=H(l1), json={"id": "x1", "name": "x"}).status_code == 403  # admin only
    assert lan.client.get("/api/v1/hub/users", headers=H(l1)).status_code == 403
    assert lan.client.get("/api/v1/hub/lines").status_code == 401  # no token


def test_hub_password_rules_and_lockout(lan):
    codes = [lan.client.post("/api/v1/hub/login", json={"username": "admin", "password": "x"}).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 401, 429]
    lan.clock.advance(31)
    tok = lan.client.post("/api/v1/hub/login", json={"username": "admin", "password": "admin"}).json()
    assert tok["must_change"] is True
    assert lan.client.get("/api/v1/hub/lines", headers=H(tok["token"])).status_code == 403  # default password not changed
    assert lan.client.post("/api/v1/hub/password", headers=H(tok["token"]), json={"old": "admin", "new": "admin"}).status_code == 422
    assert lan.client.post("/api/v1/hub/password", headers=H(tok["token"]), json={"old": "admin", "new": "hub-admin-1"}).status_code == 200
    assert lan.client.get("/api/v1/hub/lines", headers=H(tok["token"])).status_code == 200
    lan.clock.advance(121)
    assert lan.client.get("/api/v1/hub/lines", headers=H(tok["token"])).status_code == 401  # idle expiry


# ------------------------------------------------------------ line reports ---
def produce(lan, plan: dict[Station, int], minutes: int = 10):
    """Advance the shared clock in 10 s steps; each station completes one product every `cycle` seconds."""
    for sec in range(10, minutes * 60 + 1, 10):
        lan.clock.advance(10)
        for st, cycle in plan.items():
            if sec % cycle == 0:
                st.signal()


def test_flow_line_report_finds_the_bottleneck_wip_and_downtime(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    a, b = lan.station("st_a", "Trạm 1 - Lắp"), lan.station("st_b", "Trạm 2 - Kiểm")
    pair(lan, a, "lap_a", 1, t)
    pair(lan, b, "lap_a", 2, t)
    for st in (a, b):
        st.ctrl.start_shift(PROFILE, None)
        st.ctrl.start_position("p1", "SP-A")  # one takt for the whole line: 30 s
    produce(lan, {a: 30, b: 40}, minutes=10)  # A keeps takt, B needs 40 s per product
    b.ctrl.start_hold("p1")
    lan.clock.advance(60)
    b.ctrl.end_hold("p1", "equipment_failure")
    for st in (a, b):
        st.ctrl.end_shift()
        assert st.sync.run_once()

    t = lan.client.post("/api/v1/hub/login", json={"username": "admin", "password": "hub-admin-1"}).json()["token"]  # old token idled out
    rep = lan.client.get("/api/v1/hub/lines/lap_a/report?date=2026-03-01", headers=H(t)).json()
    stages = {s["station_id"]: s for s in rep["stages"]}
    assert stages["st_a"]["actual_qty"] == 20 and stages["st_b"]["actual_qty"] == 15
    assert rep["output"] == 15  # flow: the last stage decides
    assert rep["takt_s"] == pytest.approx(30)
    assert rep["bottleneck"]["station_id"] == "st_b"
    assert stages["st_b"]["utilisation"] == pytest.approx(40 / 30, rel=0.02)
    assert stages["st_a"]["utilisation"] == pytest.approx(1.0, rel=0.02)
    assert rep["pareto"][0]["reason"] == "equipment_failure" and rep["pareto"][0]["seconds"] == pytest.approx(60)
    assert stages["st_b"]["availability"] == pytest.approx(600 / 660, rel=0.01)
    assert stages["st_b"]["oee"] is not None
    wip = rep["wip"][0]
    assert (wip["from"], wip["to"]) == ("Trạm 1 - Lắp", "Trạm 2 - Kiểm") and wip["max"] >= 5 and wip["last"] == 5
    assert rep["stations_without_data"] == []
    csv = lan.client.get("/api/v1/hub/lines/lap_a/report.csv?date=2026-03-01", headers=H(t))
    assert csv.status_code == 200 and "equipment_failure" in csv.text and "Trạm 2 - Kiểm" in csv.text
    empty = lan.client.get("/api/v1/hub/lines/lap_a/report?date=2026-03-05", headers=H(t)).json()
    assert empty["output"] == 0 and len(empty["stations_without_data"]) == 2


def test_independent_line_sums_its_stations(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_b", {**LINE_CFG, "products": [{"code": "SP-A", "name": "A", "target_tact_s": 30},
                                                            {"code": "SP-B", "name": "B", "target_tact_s": 60}]})
    a, b = lan.station("ind_a", "Trạm A"), lan.station("ind_b", "Trạm B")
    pair(lan, a, "lap_b", 1, t)
    pair(lan, b, "lap_b", 2, t)
    a.ctrl.start_shift(PROFILE)
    b.ctrl.start_shift(PROFILE)
    a.ctrl.start_position("p1", "SP-A")  # each station its own product and tact
    b.ctrl.start_position("p1", "SP-B")
    produce(lan, {a: 30, b: 60}, minutes=10)
    for st in (a, b):
        st.ctrl.end_shift()
        st.sync.run_once()
    rep = lan.svc.line_report("lap_b", "2026-03-01")
    assert rep["output"] == 20 + 10 and rep["wip"] == [] and rep["bottleneck"] is None
    assert rep["target"] == 20 + 10
    assert {s["station_id"] for s in rep["stages"]} == {"ind_a", "ind_b"}


def test_changeover_pairs_and_noise_are_reported(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_b", {**LINE_CFG, "products": [{"code": "SP-A", "name": "A", "target_tact_s": 30},
                                                            {"code": "SP-B", "name": "B", "target_tact_s": 60}]})
    a = lan.station("ind_a", "Trạm A")
    pair(lan, a, "lap_b", 1, t)
    a.ctrl.start_shift(PROFILE)
    a.ctrl.start_position("p1", "SP-A")
    for _ in range(3):
        lan.clock.advance(30)
        a.signal()
    lan.clock.advance(3)
    a.signal()  # noise: 3 s after a real signal, below the 25 % floor
    a.ctrl.stop_position("p1")
    lan.clock.advance(120)  # changeover
    a.ctrl.start_position("p1", "SP-B")
    lan.clock.advance(60)
    a.signal()
    a.ctrl.end_shift()
    a.sync.run_once()
    rep = lan.svc.line_report("lap_b", "2026-03-01")
    assert rep["changeovers"] == [{"from": "SP-A", "to": "SP-B", "count": 1, "total_s": pytest.approx(120), "avg_s": pytest.approx(120)}]
    assert rep["noise_total"] == 1


# ------------------------------------------------------------- hand-over ---
def test_worker_handover_mid_shift_is_traceable(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    st = lan.station("st1", "Trạm 1")
    pair(lan, st, "lap_a", 1, t)
    st.ctrl.start_shift(PROFILE, {"p1": "NV1"})
    st.ctrl.start_position("p1", "SP-A")
    for _ in range(2):
        lan.clock.advance(30)
        st.signal()
    st.ctrl.change_worker("p1", "NV2")
    st.ctrl.change_worker("p1", "NV2")  # same worker again: nothing happens
    with pytest.raises(UnknownWorker):
        st.ctrl.change_worker("p1", "NOBODY")
    for _ in range(3):
        lan.clock.advance(30)
        st.signal()
    snap = st.ctrl.snapshot()["positions"][0]
    assert (snap["worker_code"], snap["worker_name"]) == ("NV2", "Trần Thị Bình") and snap["actual_qty"] == 5
    ev = [e for e in st.repo.events_after(0) if e["kind"] == "normal"]
    assert [e["worker_code"] for e in ev] == ["NV1", "NV1", "NV2", "NV2", "NV2"]  # each cycle keeps the worker of its time
    changes = st.repo.list_worker_changes(st.ctrl.snapshot()["shift"]["shift_id"])
    assert len(changes) == 1 and (changes[0]["prev_worker_code"], changes[0]["worker_code"]) == ("NV1", "NV2")
    ended = st.ctrl.end_shift()
    s = st.ctrl.shift_summary(ended["shift_id"])
    p = s["positions"][0]
    assert [(w["worker_code"], w["qty"]) for w in sorted(p["workers"], key=lambda w: w["worker_code"])] == [("NV1", 2), ("NV2", 3)]
    assert p["worker_code"] == "NV2" and len(s["worker_changes"]) == 1
    assert st.sync.run_once()
    rep = lan.svc.line_report("lap_a", "2026-03-01")
    assert {(w["worker_code"], w["qty"]) for w in rep["workers"]} == {("NV1", 2), ("NV2", 3)} and rep["handovers"] == 1


def test_handover_survives_a_restart_and_rejects_strangers(lan):
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    st = lan.station("st1", "Trạm 1")
    pair(lan, st, "lap_a", 1, t)
    st.ctrl.start_shift(PROFILE, {"p1": "NV1"})
    st.ctrl.change_worker("p1", "NV2")
    st.ctrl.heartbeat()
    st.repo.close()
    repo2 = Repository(st.settings.db_path)
    ctrl2 = StationController(st.settings, repo2, FakeClock(lan.clock.now().utc, start_mono=3.0))
    ctrl2.resume_shift()
    assert ctrl2.snapshot()["positions"][0]["worker_code"] == "NV2"
    repo2.close()
    st.repo = Repository(st.settings.db_path)


# ------------------------------------------------------- station endpoints ---
def test_station_http_endpoints_for_pairing_and_handover(lan, tmp_path):
    """The station UI pairs through /api/v1/admin/line/pair and hands over through /positions/{pid}/worker."""
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    clock = lan.clock
    s = make_settings(tmp_path, "web_st", "Trạm web")
    repo = Repository(s.db_path)
    ctrl = StationController(s, repo, clock)
    auth = AdminAuth(repo, clock, s)
    app = create_app(s, ctrl, auth, sync=LineSync(ctrl, lan.net))
    c = TestClient(app)
    assert c.get("/api/v1/line/status").json()["paired"] is False
    tok = c.post("/api/v1/admin/login", json={"password": "admin"}).json()["token"]
    c.post("/api/v1/admin/password", headers={"X-Admin-Token": tok}, json={"old": "admin", "new": "station-pass-1"})
    assert c.post("/api/v1/admin/line/pair", json={"hub_url": HUB, "code": "x"}).status_code == 401  # needs the manager token
    code = lan.client.post("/api/v1/hub/lines/lap_a/pairing", headers=H(t), json={"station_order": 1}).json()["code"]
    bad = c.post("/api/v1/admin/line/pair", headers={"X-Admin-Token": tok}, json={"hub_url": HUB, "code": "NOPE0000"})
    assert bad.status_code == 502
    ok = c.post("/api/v1/admin/line/pair", headers={"X-Admin-Token": tok}, json={"hub_url": HUB, "code": code})
    assert ok.status_code == 200 and ok.json()["info"]["paired"]
    st = c.get("/api/v1/line/status").json()
    assert st["line_id"] == "lap_a" and st["name"] == "Dây chuyền lắp ráp A" and "token" not in st
    assert c.get("/api/v1/config").json()["line"]["paired"] is True
    r = c.put("/api/v1/admin/settings", headers={"X-Admin-Token": tok}, json={"limits": {"floor_pct": 5}})
    assert r.status_code == 409 and r.json()["error"] == "managed_by_line"
    ctrl.start_shift(PROFILE, {"p1": "NV1"})
    assert c.post("/api/v1/positions/p1/worker", json={"worker_code": "NV2"}).status_code == 200
    assert c.post("/api/v1/positions/p1/worker", json={"worker_code": "ZZ"}).json()["error"] == "unknown_worker"
    assert c.get("/api/v1/state").json()["positions"][0]["worker_code"] == "NV2"
    assert c.post("/api/v1/admin/line/unpair", headers={"X-Admin-Token": tok}).json()["paired"] is False
    repo.close()


def test_report_of_a_shift_in_progress_uses_the_live_figures(lan):
    """An open run has no effective time in the log yet; the report must not show zero operating time / target."""
    t = admin_token(lan)
    lan.store.set_config("lap_a", LINE_CFG)
    st = lan.station("st1", "Trạm 1")
    pair(lan, st, "lap_a", 1, t)
    st.ctrl.start_shift(PROFILE)
    st.ctrl.start_position("p1", "SP-A")
    for _ in range(6):
        lan.clock.advance(30)
        st.signal()
    assert st.sync.run_once()  # shift still open: the push carries the live accumulators
    s = lan.svc.line_report("lap_a", "2026-03-01")["stages"][0]
    assert s["actual_qty"] == 6 and s["operating_s"] == pytest.approx(180) and s["target_qty"] == 6
    assert s["availability"] == 1.0 and s["performance"] == pytest.approx(1.0)


def test_hub_store_is_safe_against_the_stations_own_threads(lan):
    """The hub endpoints (thread pool) and the station's controller thread share one SQLite file: the hub has its
    own connection + lock, so concurrent writes on the station side never corrupt a hub read."""
    import threading

    lan.store.create_line("lap_b", "Chuyền B")
    st = lan.station("st1", "Trạm 1")
    errors: list[BaseException] = []
    stop = threading.Event()

    def station_side() -> None:
        try:
            i = 0
            while not stop.is_set():
                with st.ctrl.repo.transaction():
                    st.ctrl.repo.set_meta("probe", str(i))
                i += 1
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def hub_side() -> None:
        try:
            for _ in range(400):
                assert lan.store.get_line("lap_b")["config"]["products"] == []
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    writer = threading.Thread(target=station_side)
    readers = [threading.Thread(target=hub_side) for _ in range(4)]
    writer.start()
    for t in readers:
        t.start()
    for t in readers:
        t.join()
    stop.set()
    writer.join()
    assert not errors, errors[:1]
