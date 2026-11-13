"""Line / station / worker context on every record, worker selection at shift start, independent product changes."""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tactmon.core.clock import FakeClock
from tactmon.core.models import ProductSpec, ShiftProfile
from tactmon.service.auth import DEFAULT_PASSWORD, AdminAuth
from tactmon.service.controller import StationController, UnknownWorker, WorkerRequired
from tactmon.signals import SimulatedSource
from tactmon.storage.repository import Repository
from tactmon.storage.schema import MIGRATIONS
from tactmon.web.app import create_app

from conftest import local
from test_controller import PROFILE, boot, make_settings, pos


@pytest.fixture
def env(tmp_path):
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path)
    settings.require_worker = True
    settings.line_name, settings.station_name = "Dây chuyền A", "Trạm lắp ráp 2"
    ctrl, src, repo = boot(settings, clock)
    now = clock.now().utc
    repo.upsert_product(ProductSpec("A", "Sản phẩm A", 30), now)
    repo.upsert_product(ProductSpec("B", "Sản phẩm B", 60), now)
    for pid, code, name in [("p1", "NV001", "Nguyễn Văn An"), ("p1", "NV002", "Trần Thị Bình"),
                            ("p2", "NV003", "Lê Quốc Cường")]:
        repo.add_worker(pid, code, name, now)
    yield clock, settings, ctrl, src, repo
    repo.close()


WORKERS = {"p1": "NV001", "p2": "NV003"}


def test_roster_is_per_position_and_add_one_by_one(env):
    clock, _, ctrl, _, repo = env
    assert [w["code"] for w in ctrl.list_workers("p1")] == ["NV001", "NV002"]
    assert [w["code"] for w in ctrl.list_workers("p2")] == ["NV003"]
    repo.add_worker("p2", "NV009", "Võ Thị Hoa", clock.now().utc)
    repo.add_worker("p2", "NV009", "Võ Thị Hoa (sửa tên)", clock.now().utc)  # same code: rename, not duplicate
    assert [w["name"] for w in ctrl.list_workers("p2") if w["code"] == "NV009"] == ["Võ Thị Hoa (sửa tên)"]
    repo.deactivate_worker("p2", "NV009", clock.now().utc)
    assert "NV009" not in [w["code"] for w in ctrl.list_workers("p2")]


def test_shift_cannot_start_without_picking_a_worker_per_position(env):
    _, _, ctrl, _, _ = env
    with pytest.raises(WorkerRequired):
        ctrl.start_shift(PROFILE)
    with pytest.raises(WorkerRequired):
        ctrl.start_shift(PROFILE, {"p1": "NV001"})  # p2 missing
    with pytest.raises(UnknownWorker):
        ctrl.start_shift(PROFILE, {"p1": "NV001", "p2": "NV001"})  # NV001 belongs to p1's roster only
    assert ctrl.snapshot()["shift"] is None  # nothing half-started


def test_every_record_carries_line_station_position_worker_product(env):
    clock, _, ctrl, src, repo = env
    sid = ctrl.start_shift(PROFILE, WORKERS)
    snap = ctrl.snapshot()
    assert (snap["line_name"], snap["station_name"]) == ("Dây chuyền A", "Trạm lắp ráp 2")
    assert (pos(snap, "p1")["worker_code"], pos(snap, "p1")["worker_name"]) == ("NV001", "Nguyễn Văn An")
    assert pos(snap, "p2")["worker_name"] == "Lê Quốc Cường"

    src.trigger("ch1")  # before Start: ignored, no product yet
    ctrl.start_position("p1", "A")
    clock.advance(30)
    src.trigger("ch1")
    ctrl.start_hold("p1")
    clock.advance(5)
    ctrl.end_hold("p1", "equipment_failure")
    ctrl.end_shift()

    ev = repo.shift_events(sid)
    ignored, normal = ev[0], ev[1]
    assert ignored["kind"] == "ignored" and ignored["product_code"] is None and ignored["worker_code"] == "NV001"
    assert (normal["line_name"], normal["station_name"], normal["position_name"]) == ("Dây chuyền A", "Trạm lắp ráp 2", "P1")
    assert (normal["worker_code"], normal["worker_name"]) == ("NV001", "Nguyễn Văn An")
    assert (normal["product_code"], normal["product_name"]) == ("A", "Sản phẩm A")
    run = repo.list_runs(sid)[0]
    assert (run["worker_code"], run["worker_name"], run["position_name"]) == ("NV001", "Nguyễn Văn An", "P1")
    hold = repo.list_holds(sid)[0]
    assert (hold["worker_code"], hold["position_name"]) == ("NV001", "P1")
    # the same fields come out of the cursor feed used by the future central collector
    feed = repo.events_after(0)
    assert all(e["line_name"] == "Dây chuyền A" and e["worker_code"] for e in feed)


def test_history_keeps_the_names_of_the_time_even_after_edits(env):
    clock, settings, ctrl, _, repo = env
    sid = ctrl.start_shift(PROFILE, WORKERS)
    ctrl.start_position("p1", "A")
    ctrl.set_tunables({"line_name": "Dây chuyền B", "station_name": "Trạm mới"})  # leader renames mid-shift
    assert ctrl.snapshot()["line_name"] == "Dây chuyền A"  # the running shift keeps its own context
    ctrl.end_shift()
    repo.add_worker("p1", "NV001", "Tên đã đổi", clock.now().utc)  # roster edit afterwards
    s = ctrl.shift_summary(sid)
    assert (s["line_name"], s["station_name"]) == ("Dây chuyền A", "Trạm lắp ráp 2")
    assert s["positions"][0]["worker_name"] == "Nguyễn Văn An"
    sid2 = ctrl.start_shift(PROFILE, WORKERS)
    assert ctrl.snapshot()["line_name"] == "Dây chuyền B" and ctrl.shift_summary(sid2)["positions"][0]["worker_name"] == "Tên đã đổi"


def test_context_survives_a_restart(env):
    clock, settings, ctrl, src, repo = env
    ctrl.start_shift(PROFILE, WORKERS)
    ctrl.start_position("p2", "A")
    clock.advance(10)
    ctrl.heartbeat()
    repo.close()
    new = FakeClock(clock.now().utc, start_mono=5.0)
    repo2 = Repository(settings.db_path)
    ctrl2 = StationController(settings, repo2, new)
    ctrl2.resume_shift()
    snap = ctrl2.snapshot()
    assert snap["line_name"] == "Dây chuyền A" and pos(snap, "p2")["worker_code"] == "NV003"
    new.advance(35)
    src2 = SimulatedSource(new)
    src2.start(ctrl2.handle_signal)
    src2.trigger("ch2")
    e = repo2.events_after(0)[-1]
    assert (e["kind"], e["worker_code"], e["product_code"], e["station_name"]) == ("normal", "NV003", "A", "Trạm lắp ráp 2")
    repo2.close()


def test_csv_and_summary_have_the_full_production_record(env):
    clock, _, ctrl, src, _ = env
    sid = ctrl.start_shift(PROFILE, WORKERS)
    ctrl.start_position("p1", "A")
    clock.advance(30)
    src.trigger("ch1")
    ended = ctrl.end_shift()
    cycles = next(Path(f) for f in ended["files"] if f.endswith("_cycles.csv"))
    summary = next(Path(f) for f in ended["files"] if f.endswith("_summary.csv"))
    row = next(csv.DictReader(cycles.open(encoding="utf-8-sig")))
    assert (row["line"], row["station"], row["position_name"], row["worker_code"], row["worker_name"],
            row["product_code"], row["product_name"]) == ("Dây chuyền A", "Trạm lắp ráp 2", "P1", "NV001",
                                                           "Nguyễn Văn An", "A", "Sản phẩm A")
    text = summary.read_text(encoding="utf-8-sig")
    assert "Dây chuyền A" in text and "Nguyễn Văn An" in text and sid in text


def test_stations_change_product_at_different_times(env):
    """Positions are independent: p1 changes product while p2 keeps running and counting."""
    clock, _, ctrl, src, _ = env
    ctrl.start_shift(PROFILE, WORKERS)
    ctrl.start_position("p1", "A")
    ctrl.start_position("p2", "A")
    clock.advance(30)
    src.trigger("ch1")
    src.trigger("ch2")
    ctrl.stop_position("p1")  # p1 starts its changeover...
    clock.advance(60)
    src.trigger("ch2")  # ...p2 completes another product meanwhile
    s = ctrl.snapshot()
    assert pos(s, "p1")["state"] == "idle" and pos(s, "p1")["had_run"] and pos(s, "p1")["changeover_s"] == 60
    assert pos(s, "p2")["state"] == "running" and pos(s, "p2")["actual_qty"] == 2
    ctrl.start_position("p1", "B")  # p1 resumes on another product
    clock.advance(70)
    s = ctrl.snapshot()
    assert pos(s, "p1")["product_code"] == "B" and pos(s, "p2")["product_code"] == "A"
    assert pos(s, "p1")["target_tact_s"] == 60 and pos(s, "p2")["target_tact_s"] == 30


def test_migration_v2_to_v3_keeps_data(tmp_path):
    path = tmp_path / "v2.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    for v in (1, 2):
        sql = "\n".join(line.split("--", 1)[0] for line in MIGRATIONS[v].splitlines())
        for stmt in sql.split(";"):
            if stmt.strip():
                db.execute(stmt)
        db.execute("INSERT INTO schema_version VALUES (?)", (v,))
    db.execute("INSERT INTO shifts(id, station_id, profile_json, started_utc, status) VALUES ('s1','st','{}','x','closed')")
    db.commit()
    db.close()
    repo = Repository(path)
    cols = {r["name"] for r in repo._db.execute("PRAGMA table_info(events)")}
    assert {"line_name", "worker_code", "product_name"} <= cols
    assert repo.shift_context("s1") == ("", "", {})  # old shifts have no context: empty, not an error
    repo.add_worker("p1", "X", "Y", FakeClock(local(8)).now().utc)
    repo.close()


# ---------------------------------------------------------------------- API ---
@pytest.fixture
def web(tmp_path):
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path)
    settings.require_worker = True
    repo = Repository(settings.db_path)
    ctrl = StationController(settings, repo, clock)
    auth = AdminAuth(repo, clock, settings)
    repo.upsert_product(ProductSpec("A", "A", 30), clock.now().utc)
    client = TestClient(create_app(settings, ctrl, auth, source=SimulatedSource(clock)))
    with client:
        yield client, clock
    repo.close()


def test_workers_api_roster_and_forced_selection(web):
    c, _ = web
    assert c.get("/api/v1/workers?position_id=p1").json() == []
    r = c.post("/api/v1/shift/start", json={})
    assert r.status_code == 422 and r.json()["error"] == "worker_required"
    # adding workers needs the leader password
    assert c.post("/api/v1/admin/workers", json={"position_id": "p1", "code": "NV1", "name": "An"}).status_code == 401
    tok = c.post("/api/v1/admin/login", json={"password": DEFAULT_PASSWORD}).json()["token"]
    h = {"X-Admin-Token": tok}
    c.post("/api/v1/admin/password", headers=h, json={"old": DEFAULT_PASSWORD, "new": "leader-pass-1"})
    for pid, code, name in [("p1", "NV1", "Nguyễn Văn An"), ("p1", "NV2", "Trần Thị Bình"), ("p2", "NV3", "Lê Cường")]:
        assert c.post("/api/v1/admin/workers", headers=h, json={"position_id": pid, "code": code, "name": name}).status_code == 200
    assert c.post("/api/v1/admin/workers", headers=h, json={"position_id": "zz", "code": "1", "name": "x"}).status_code == 404
    assert [w["name"] for w in c.get("/api/v1/workers?position_id=p1").json()] == ["Nguyễn Văn An", "Trần Thị Bình"]
    assert c.post("/api/v1/shift/start", json={"workers": {"p1": "NV1", "p2": "NV1"}}).json()["error"] == "unknown_worker"
    assert c.post("/api/v1/shift/start", json={"workers": {"p1": "NV2", "p2": "NV3"}}).status_code == 200
    p = c.get("/api/v1/state").json()["positions"]
    assert [(x["worker_code"], x["worker_name"]) for x in p] == [("NV2", "Trần Thị Bình"), ("NV3", "Lê Cường")]
    assert c.delete("/api/v1/admin/workers/p1/NV2", headers=h).status_code == 200
    cfg = c.get("/api/v1/config").json()
    assert cfg["line_name"] == "Dây chuyền 1" and cfg["station_name"] == "Trạm 1"


def test_leader_edits_line_and_station_names(web):
    c, _ = web
    tok = c.post("/api/v1/admin/login", json={"password": DEFAULT_PASSWORD}).json()["token"]
    h = {"X-Admin-Token": tok}
    c.post("/api/v1/admin/password", headers=h, json={"old": DEFAULT_PASSWORD, "new": "leader-pass-1"})
    r = c.put("/api/v1/admin/settings", headers=h, json={"line_name": " Chuyền lắp ráp 3 ", "station_name": "Trạm 7"})
    assert r.status_code == 200 and r.json()["line_name"] == "Chuyền lắp ráp 3"
    assert c.get("/api/v1/config").json()["station_name"] == "Trạm 7"
    assert c.put("/api/v1/admin/settings", headers=h, json={"line_name": "  "}).status_code == 422
