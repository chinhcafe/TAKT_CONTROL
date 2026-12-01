"""One file on every Pi, the station chosen on each Pi's own screen."""

from __future__ import annotations

import pytest

from tactmon.core.clock import FakeClock
from tactmon.core.models import ShiftProfile
from tactmon.linefile import load, write
from tactmon.linefile.sample import sample
from tactmon.service.controller import NotFound, PlanChanged, SettingsLocked, StationNotChosen
from tactmon.storage.repository import Repository

from conftest import local
from test_controller import boot, make_settings
from test_linefile_api import BIN, station_admin
from test_hub import lan  # noqa: F401  (fixture)


@pytest.fixture
def pi(tmp_path):
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path)
    ctrl, _, repo = boot(settings, clock)
    yield clock, settings, ctrl, repo, tmp_path
    repo.close()


def docs():
    return load(write(sample()))[0]


def test_the_same_file_on_a_new_pi_loads_the_shared_part_and_waits_for_the_station(pi):
    _, settings, ctrl, repo, _ = pi
    ctrl.apply_line_file(docs())  # no station named
    assert [p.code for p in repo.list_products()] == ["SP-001", "SP-002"]  # shared part is in
    assert [p.name for p in repo.list_profiles()] == ["Ca sáng", "Ca đêm"]
    assert ctrl.public_config()["station_pending"] is True
    assert [w["code"] for w in repo.list_workers()] == ["001", "002"]  # only the people every station may use
    with pytest.raises(StationNotChosen):
        ctrl.start_shift(repo.list_profiles()[0], {})
    info = ctrl.line_stations()
    assert info["has_file"] and info["pending"] and info["current"] is None
    assert [(s["key"], s["positions"], s["workers"]) for s in info["stations"]] == [("T1", 2, 2), ("T2", 1, 3)]


def test_choosing_a_station_shows_a_preview_then_loads_that_station_only(pi):
    _, settings, ctrl, repo, _ = pi
    ctrl.apply_line_file(docs())
    plan = ctrl.preview_station_change("T2")
    sections = {c.section for c in plan.changes}
    assert sections <= {"station", "positions", "workers"}  # never the shared part again
    assert ctrl.public_config()["station_pending"] is True  # looking changes nothing
    done = ctrl.apply_station_change("T2", plan.digest)
    assert done.station == "T2"
    assert settings.station_name == "Trạm 2" and [p.position_id for p in settings.positions] == ["p1"]
    assert settings.signals.gpio["channels"] == {"ch1": 26}
    assert [w["code"] for w in repo.list_workers("p1")] == ["001", "002", "003"]
    assert ctrl.public_config()["station_pending"] is False
    assert ctrl.line_stations()["current"] == "T2"
    ctrl.start_shift(repo.list_profiles()[0], {"p1": "003"})  # now it can


def test_changing_station_later_swaps_positions_and_roster_but_keeps_screen_edits(pi):
    from tactmon.core.models import ProductSpec

    clock, settings, ctrl, repo, _ = pi
    ctrl.apply_line_file(docs(), "T1")
    repo.upsert_product(ProductSpec("ADDED", "Added on the screen", 12), clock.now().utc)
    ctrl.apply_station_change("T2")
    assert "ADDED" in [p.code for p in repo.list_products()]  # products are not part of a station change
    assert [p.position_id for p in settings.positions] == ["p1"] and settings.station_name == "Trạm 2"
    ctrl.apply_station_change("T1")
    assert [p.position_id for p in settings.positions] == ["p1", "p2"] and settings.signals.gpio["channels"] == {"ch1": 26, "ch2": 19}
    assert [w["code"] for w in repo.list_workers("p2")] == ["001", "002"]  # T2's own worker is gone from the roster


def test_a_station_with_nobody_empties_the_roster_and_the_preview_says_who_goes(pi):
    _, _, ctrl, repo, _ = pi
    d = docs()
    d.workers = [w for w in d.workers if w.station == "T2"]  # nobody for T1
    ctrl.apply_line_file(d, "T2")
    plan = ctrl.preview_station_change("T1")
    removed = next(c for c in plan.changes if c.section == "workers").removed
    assert len(removed) == 1 and "003" in removed[0]
    ctrl.apply_station_change("T1")
    assert repo.list_workers() == []


def test_the_station_a_pi_already_has_is_kept_when_the_file_is_loaded_again(pi):
    _, settings, ctrl, _, _ = pi
    ctrl.apply_line_file(docs(), "T2")
    again = ctrl.preview_line_file(docs())  # an updated file, no station named
    assert not again.deferred and again.station == "T2"


def test_nothing_changes_during_a_shift_or_without_a_stored_file(pi):
    _, settings, ctrl, repo, _ = pi
    with pytest.raises(NotFound):
        ctrl.preview_station_change("T1")
    ctrl.apply_line_file(docs(), "T1")
    ctrl.start_shift(repo.list_profiles()[0], {"p1": "001", "p2": "001"})
    assert ctrl.line_stations()["shift_open"] is True
    with pytest.raises(SettingsLocked):
        ctrl.apply_station_change("T2")
    assert settings.station_name == "Trạm 1"


def test_a_preview_that_went_stale_is_refused(pi):
    _, _, ctrl, repo, _ = pi
    ctrl.apply_line_file(docs())
    plan = ctrl.preview_station_change("T1")
    repo.add_worker("*", "777", "Someone added meanwhile", ctrl.clock.now().utc)
    with pytest.raises(PlanChanged):
        ctrl.apply_station_change("T1", plan.digest)


def test_a_pi_without_a_line_file_has_nothing_to_choose(pi):
    assert pi[2].line_stations() == {"has_file": False, "current": None, "pending": False, "stations": [], "shift_open": False}


def test_the_stored_file_survives_a_restart(pi):
    clock, _, ctrl, repo, tmp = pi
    ctrl.apply_line_file(docs())
    repo.close()
    fresh = make_settings(tmp)
    ctrl2, _, repo2 = boot(fresh, clock)
    assert ctrl2.line_stations()["pending"] is True and len(ctrl2.line_stations()["stations"]) == 2
    ctrl2.apply_station_change("T1")
    assert fresh.station_name == "Trạm 1"
    repo2.close()


def test_the_screen_flow_over_http(lan):  # noqa: F811
    head = station_admin(lan.client)
    base = "/api/v1/admin/linefile"
    assert lan.client.get(f"{base}/stations", headers=head).json()["has_file"] is False
    data = write(sample())
    plan = lan.client.post(f"{base}/preview", content=data, headers=head).json()["plan"]
    assert lan.client.post(f"{base}/apply?digest={plan['digest']}", content=data, headers=head).status_code == 200
    stations = lan.client.get(f"{base}/stations", headers=head).json()
    assert stations["pending"] and [s["key"] for s in stations["stations"]] == ["T1", "T2"]
    assert lan.client.get("/api/v1/config").json()["station_pending"] is True
    blocked = lan.client.post("/api/v1/shift/start", json={})
    assert blocked.status_code == 409 and blocked.json()["error"] == "station_not_chosen"
    preview = lan.client.post(f"{base}/station/preview?station=T2", headers=head).json()["plan"]
    assert {c["section"] for c in preview["changes"]} <= {"station", "positions", "workers"}
    stale = lan.client.post(f"{base}/station/apply?station=T2&digest=0000", headers=head)
    assert stale.status_code == 409 and stale.json()["error"] == "line_file_changed"
    done = lan.client.post(f"{base}/station/apply?station=T2&digest={preview['digest']}", headers=head)
    assert done.status_code == 200, done.text
    assert lan.settings.station_name == "Trạm 2"
    assert lan.client.get("/api/v1/config").json()["station_pending"] is False
    for url in (f"{base}/stations",):
        assert lan.client.get(url).status_code == 401  # the password is still needed
    assert lan.client.post(f"{base}/station/apply?station=T1&digest=x").status_code == 401
