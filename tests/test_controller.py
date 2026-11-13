"""Service-level tests: controller + real SQLite file + SimulatedSource + fake clock."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from tactmon.config import Settings, load_settings
from tactmon.core.clock import FakeClock, iso_utc
from tactmon.core.limits import CycleLimits
from tactmon.core.models import InvalidProduct, PositionConfig, ProductSpec, ShiftProfile
from tactmon.service.controller import (
    NoActiveShift,
    RecoveryPending,
    ShiftAlreadyOpen,
    StationController,
)
from tactmon.signals import SimulatedSource, build_source
from tactmon.storage.repository import Repository

from conftest import local, win

PROFILE = ShiftProfile("Ca sáng", (win("12:00", "12:30"),))


def make_settings(tmp_path: Path, debounce: float = 1.0) -> Settings:
    s = Settings()
    s.db_path = str(tmp_path / "t.db")
    s.require_worker = False  # worker selection has its own tests (test_traceability.py)
    s.exports_dir = str(tmp_path / "exports")
    s.messages_path = str(Path(__file__).parent.parent / "config" / "messages.json")
    s.positions = [PositionConfig("p1", "P1", debounce), PositionConfig("p2", "P2", debounce)]
    s.signals.channel_map = {"ch1": "p1", "ch2": "p2"}
    return s


def boot(settings: Settings, clock: FakeClock, ids=None):
    repo = Repository(settings.db_path)
    ctrl = StationController(settings, repo, clock) if ids is None else StationController(settings, repo, clock, ids)
    src = SimulatedSource(clock)
    src.start(ctrl.handle_signal)
    return ctrl, src, repo


@pytest.fixture
def env(tmp_path):
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path)
    ctrl, src, repo = boot(settings, clock)
    repo.upsert_product(ProductSpec("A", "Sản phẩm A", 30), clock.now().utc)
    repo.upsert_product(ProductSpec("B", "Sản phẩm B", 60), clock.now().utc)
    yield clock, settings, ctrl, src, repo
    repo.close()


def pos(snap, pid):
    return next(p for p in snap["positions"] if p["position_id"] == pid)


def test_full_flow_through_signal_source(env):
    clock, _, ctrl, src, repo = env
    ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    clock.advance(30)
    src.trigger("ch1")
    clock.advance(28)
    src.trigger("ch1")

    s = ctrl.snapshot()
    p1, p2 = pos(s, "p1"), pos(s, "p2")
    assert p1["actual_qty"] == 2 and p1["target_qty"] == 1 and p1["qty_diff"] == 1
    assert p1["avg_tact_s"] == 29 and p1["tact_diff_s"] == -1
    assert p2["state"] == "idle" and p2["actual_qty"] == 0
    assert s["shift"]["profile_name"] == "Ca sáng"
    assert [e["tact_s"] for e in repo.events_after(0)] == [30, 28]


def test_ignored_signals_are_logged_but_not_counted(env):
    clock, _, ctrl, src, repo = env
    ctrl.start_shift(PROFILE)
    clock.advance(3)
    src.trigger("ch1")  # position not started
    src.trigger("ch9")  # unmapped channel: must not raise
    ctrl.start_position("p1", "A")
    clock.advance(0.3)
    src.trigger("ch1")  # debounce after Start
    ev = repo.events_after(0)
    assert [(e["kind"], e["reason"]) for e in ev] == [("ignored", "not_started"), ("ignored", "debounce")]
    assert pos(ctrl.snapshot(), "p1")["actual_qty"] == 0


def test_signal_without_shift_does_nothing(env):
    _, _, ctrl, src, repo = env
    src.trigger("ch1")
    assert repo.count_events() == 0


def test_guards(env):
    clock, _, ctrl, _, _ = env
    with pytest.raises(NoActiveShift):
        ctrl.start_position("p1", "A")
    ctrl.start_shift(PROFILE)
    with pytest.raises(ShiftAlreadyOpen):
        ctrl.start_shift(PROFILE)
    with pytest.raises(InvalidProduct):
        ctrl.start_position("p1", "NOPE")


def test_undo_is_append_only_in_event_log(env):
    clock, _, ctrl, src, repo = env
    ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    clock.advance(30)
    src.trigger("ch1")
    ctrl.undo_last("p1")
    ev = repo.events_after(0)
    assert [e["kind"] for e in ev] == ["normal", "undo"]
    assert ev[1]["ref_uuid"] == ev[0]["uuid"]
    assert [e["seq"] for e in ev] == sorted(e["seq"] for e in ev)
    assert pos(ctrl.snapshot(), "p1")["actual_qty"] == 0
    # cursor: only newer rows
    assert [e["kind"] for e in repo.events_after(ev[0]["seq"])] == ["undo"]


def test_change_product_persists_runs_and_gaps(env):
    clock, _, ctrl, src, repo = env
    sid = ctrl.start_shift(PROFILE)
    clock.advance(10)
    ctrl.start_position("p1", "A")
    clock.advance(30)
    src.trigger("ch1")
    clock.advance(5)
    ctrl.stop_position("p1")
    clock.advance(60)
    ctrl.start_position("p1", "B")
    clock.advance(15)
    ctrl.end_shift()

    runs = repo.list_runs(sid)
    p1_runs = [r for r in runs if r["position_id"] == "p1"]
    assert [(r["product_code"], r["effective_s"], r["abandoned_cycle_s"]) for r in p1_runs] == [
        ("A", 35, 5), ("B", 15, 15),
    ]
    gaps = [(g["position_id"], g["kind"], g["effective_s"]) for g in repo.list_gaps(sid)]
    assert ("p1", "idle", 10) in gaps and ("p1", "changeover", 60) in gaps
    assert repo.get_open_shift() is None


# -------------------------------------------------------------- recovery ---
def reboot(settings: Settings, off_s: float, repo: Repository, prev: FakeClock):
    """Process dies; a new one starts `off_s` later. Monotonic clock restarts from a new origin."""
    repo.close()
    new_clock = FakeClock(prev.now().utc, start_mono=3.0)
    new_clock.advance(off_s)
    return (new_clock, *boot(settings, new_clock))


def test_recovery_resume_keeps_progress_and_excludes_outage(env):
    clock, settings, ctrl, src, repo = env
    ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    clock.advance(30)
    src.trigger("ch1")
    clock.advance(20)
    src.trigger("ch1")
    ctrl.undo_last("p1")  # undone event must stay undone after restart
    clock.advance(7)
    ctrl.heartbeat()  # last checkpoint: cycle_eff = 27
    heartbeat_utc = clock.now().utc
    clock.advance(3)  # 3 s of un-checkpointed accounting is lost by design

    clock2, ctrl2, src2, repo2 = reboot(settings, 3600, repo, clock)
    info = ctrl2.recovery_info()
    assert info is not None and info.profile_name == "Ca sáng" and not info.clock_behind
    assert info.last_seen_utc == heartbeat_utc

    src2.trigger("ch1")  # while the dialog is open signals are not counted
    assert repo2.count_events() == 3
    with pytest.raises(RecoveryPending):
        ctrl2.start_shift(PROFILE)
    assert ctrl2.snapshot()["recovery"]["shift_id"] == info.shift_id

    ctrl2.resume_shift()
    p = pos(ctrl2.snapshot(), "p1")
    assert p["cycle_elapsed_s"] == pytest.approx(27)
    assert p["actual_qty"] == 1 and p["target_qty"] == 1  # outage not counted
    clock2.advance(3)
    src2.trigger("ch1")
    assert repo2.events_after(0)[-1]["tact_s"] == pytest.approx(30)  # 27 + 3
    assert pos(ctrl2.snapshot(), "p1")["actual_qty"] == 2
    repo2.close()


def test_recovery_discard_closes_shift_at_last_seen(env):
    clock, settings, ctrl, src, repo = env
    sid = ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    clock.advance(40)
    ctrl.heartbeat()
    last_seen = iso_utc(clock.now().utc)
    clock.advance(5)

    clock2, ctrl2, _, repo2 = reboot(settings, 7200, repo, clock)
    assert ctrl2.discard_recovered_shift() == sid
    assert ctrl2.recovery_info() is None and repo2.get_open_shift() is None
    row = repo2._db.execute("SELECT * FROM shifts WHERE id=?", (sid,)).fetchone()
    assert row["status"] == "closed" and row["end_reason"] == "recovered_discard"
    assert row["ended_utc"] == last_seen
    run = repo2.list_runs(sid)[0]
    assert run["effective_s"] == pytest.approx(40) and run["ended_utc"] == last_seen
    ctrl2.start_shift(PROFILE)  # a new shift can start now
    repo2.close()


def test_recovery_flags_clock_behind(env):
    clock, settings, ctrl, _, repo = env
    ctrl.start_shift(PROFILE)
    clock.advance(100)
    ctrl.heartbeat()
    repo.close()
    past = FakeClock(local(8, 0, day=1))  # Pi without RTC booted with an older time
    repo2 = Repository(settings.db_path)
    ctrl2 = StationController(settings, repo2, past)
    assert ctrl2.recovery_info().clock_behind is True
    repo2.close()


def test_break_still_applies_after_restart(tmp_path):
    clock = FakeClock(local(11, 55))
    settings = make_settings(tmp_path)
    ctrl, src, repo = boot(settings, clock)
    repo.upsert_product(ProductSpec("B", "B", 60), clock.now().utc)
    ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "B")
    clock.advance(240)  # 11:59
    ctrl.heartbeat()
    repo.close()
    # reboot at 12:10, inside the break window
    new = FakeClock(local(12, 10), start_mono=1.0)
    repo2 = Repository(settings.db_path)
    ctrl2 = StationController(settings, repo2, new)
    ctrl2.resume_shift()
    p = pos(ctrl2.snapshot(), "p1")
    assert p["on_break"] and p["break_remaining_s"] == 20 * 60 and p["cycle_elapsed_s"] == pytest.approx(240)
    new.advance(20 * 60 + 5)
    assert pos(ctrl2.snapshot(), "p1")["cycle_elapsed_s"] == pytest.approx(245)
    repo2.close()


# ----------------------------------------------------------- misc / infra ---
def test_concurrent_signals_from_threads(tmp_path):
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path, debounce=0.0)
    settings.limits = CycleLimits(floor_pct=0)  # all signals arrive at the same fake instant
    ctrl, src, repo = boot(settings, clock)
    repo.upsert_product(ProductSpec("A", "A", 30), clock.now().utc)
    ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    ctrl.start_position("p2", "A")
    clock.advance(5)

    def hammer(ch):
        for _ in range(100):
            src.trigger(ch)

    threads = [threading.Thread(target=hammer, args=(c,)) for c in ("ch1", "ch2", "ch1", "ch2")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    s = ctrl.snapshot()
    assert pos(s, "p1")["actual_qty"] == 200 and pos(s, "p2")["actual_qty"] == 200
    assert repo.count_events("normal") == 400
    repo.close()


def test_listener_is_notified_and_cannot_break_counting(env):
    clock, _, ctrl, src, _ = env
    calls = []
    ctrl.subscribe(lambda: calls.append(1))
    ctrl.subscribe(lambda: 1 / 0)
    ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    clock.advance(30)
    src.trigger("ch1")
    assert len(calls) == 3
    assert pos(ctrl.snapshot(), "p1")["actual_qty"] == 1


def test_source_factory_and_example_config():
    cfg = load_settings(Path(__file__).parent.parent / "config" / "config.example.yaml")
    assert cfg.station_id == "station-01" and cfg.signals.channel_map == {"ch1": "p1"}
    assert isinstance(build_source(cfg, FakeClock(local(8))), SimulatedSource)
    cfg.signals.source = "gpio"  # implemented in phase 5; an empty pin map is a configuration error
    with pytest.raises(ValueError):
        build_source(cfg, FakeClock(local(8)))
    assert load_settings(None).positions[0].position_id == "p1"


def test_config_validation(tmp_path):
    bad = tmp_path / "c.yaml"
    bad.write_text("signals:\n  channel_map: {ch1: nowhere}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_settings(bad)
