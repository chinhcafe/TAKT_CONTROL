"""Noise filtering, plausibility limits, worker-cycle statistics and hold (unplanned stop)."""

from __future__ import annotations

import pytest

from tactmon.core.alerts import AlertLevel
from tactmon.core.clock import FakeClock
from tactmon.core.limits import CycleLimits
from tactmon.core.models import (
    CycleKind,
    HoldActive,
    HoldClosed,
    HoldOpened,
    HoldReasonRequired,
    InvalidTransition,
    RunClosed,
)
from tactmon.core.shift import ShiftEngine

from conftest import P_A, TZ, local, make_shift, win


def sig(shift, clock, pos="p1"):
    return shift.position(pos).signal(clock.now())[0]


def snap(shift, clock, pos="p1"):
    return shift.position(pos).snapshot(clock.now())


def started(clock, id_factory, **kw):
    s = make_shift(clock, id_factory, **kw)
    s.position("p1").start(P_A, clock.now())  # tact 30 -> floor 9 s, ceiling 60 s (defaults 30% / 200%)
    return s


# ------------------------------------------------------------- noise filter --
def test_short_signal_is_rejected_and_does_not_reset_the_timer(clock, id_factory):
    s = started(clock, id_factory)
    clock.advance(30)
    sig(s, clock)  # real cycle 1
    clock.advance(3)
    r = sig(s, clock)  # 3 s after: noise (floor = 9 s)
    assert r.kind is CycleKind.IGNORED and r.reason == "too_short" and r.tact_s == 3
    clock.advance(27)  # the real signal arrives 30 s after the true boundary
    r = sig(s, clock)
    assert r.kind is CycleKind.NORMAL and r.tact_s == 30  # not 27: noise did not move the boundary
    v = snap(s, clock)
    assert v.actual_qty == 2 and v.noise_count == 1 and v.worker_cycle_s == 30


def test_burst_of_noise_does_not_corrupt_counts_or_tact(clock, id_factory):
    s = started(clock, id_factory)
    clock.advance(30)
    sig(s, clock)
    for _ in range(4):  # contact chatter, every 2 s: beyond debounce, below the 9 s floor
        clock.advance(2)
        assert sig(s, clock).reason == "too_short"
    clock.advance(22)
    assert sig(s, clock).tact_s == 30
    v = snap(s, clock)
    assert v.actual_qty == 2 and v.noise_count == 4 and v.abnormal_count == 0
    assert [p["after_n"] for p in s.position("p1").noise_points()] == [1] * 4


def test_first_cycle_after_start_is_flagged_not_rejected(clock, id_factory):
    # the product may have been started before the Start button was pressed
    s = started(clock, id_factory)
    clock.advance(5)
    r = sig(s, clock)
    assert r.kind is CycleKind.NORMAL and r.flag == "short"
    v = snap(s, clock)
    assert v.actual_qty == 1 and v.worker_cycle_s is None and v.avg_tact_s == 5 and v.abnormal_count == 1


def test_short_policy_flag_counts_but_excludes_from_worker_cycle(clock, id_factory):
    s = started(clock, id_factory, limits=CycleLimits(short_policy="flag"))
    clock.advance(30)
    sig(s, clock)
    clock.advance(4)
    r = sig(s, clock)
    assert r.kind is CycleKind.NORMAL and r.flag == "short"
    v = snap(s, clock)
    assert v.actual_qty == 2 and v.worker_cycle_s == 30 and v.avg_tact_s == 17
    assert v.last_flag == "short"


def test_long_cycle_is_counted_but_excluded_from_worker_cycle(clock, id_factory):
    s = started(clock, id_factory)
    for dt in (30, 75, 28):  # 75 s > ceiling 60 s
        clock.advance(dt)
        sig(s, clock)
    v = snap(s, clock)
    assert v.actual_qty == 3 and v.abnormal_count == 1
    assert v.worker_cycle_s == pytest.approx(29)  # (30 + 28) / 2
    assert v.avg_tact_s == pytest.approx((30 + 75 + 28) / 3)
    assert v.tact_diff_s == pytest.approx(-1)  # worker cycle - target
    pts = s.position("p1").chart_points()
    assert [p["flag"] for p in pts] == [None, "long", None]
    assert pts[0]["floor_s"] == 9 and pts[0]["ceiling_s"] == 60


def test_limit_boundaries_are_inclusive_of_normal(clock, id_factory):
    s = started(clock, id_factory)
    clock.advance(60)  # exactly the ceiling: still normal
    assert sig(s, clock).flag is None
    clock.advance(9)  # exactly the floor: still normal
    r = sig(s, clock)
    assert r.kind is CycleKind.NORMAL and r.flag is None


def test_limits_validation():
    with pytest.raises(ValueError):
        CycleLimits(floor_pct=250, ceiling_pct=200)
    with pytest.raises(ValueError):
        CycleLimits(short_policy="drop")
    assert CycleLimits().classify(10, 30) is None


def test_noise_survives_restart_and_undo_ignores_noise(clock, id_factory):
    s = started(clock, id_factory)
    clock.advance(30)
    sig(s, clock)
    clock.advance(2)
    sig(s, clock)  # noise
    p = s.position("p1")
    p.undo_last(clock.now())  # must cancel the real cycle, not the noise mark
    assert snap(s, clock).actual_qty == 0 and snap(s, clock).noise_count == 1


# ------------------------------------------------------------------ hold ---
def test_hold_freezes_cycle_clock_and_target_and_tracks_downtime(clock, id_factory):
    s = started(clock, id_factory)
    p = s.position("p1")
    clock.advance(100)  # 3.33 units
    recs = p.hold_start(clock.now())
    assert isinstance(recs[0], HoldOpened)
    clock.advance(40)
    v = snap(s, clock)
    assert v.state == "hold" and v.alert == AlertLevel.HOLD.value
    assert v.hold_elapsed_s == 40 and v.downtime_s == 40 and v.operating_s == 100
    assert v.target_qty == 3 and v.cycle_elapsed_s == 100  # frozen
    recs = p.hold_end(clock.now(), "equipment_failure", "  motor stuck ")
    closed = recs[0]
    assert isinstance(closed, HoldClosed) and closed.effective_s == 40
    assert closed.reason == "equipment_failure" and closed.note == "motor stuck"
    clock.advance(60)
    v = snap(s, clock)
    assert v.state == "running" and v.operating_s == 160 and v.downtime_s == 40
    assert v.target_qty == 5  # floor(160 / 30): downtime did not add target
    assert v.hold_elapsed_s is None


def test_hold_end_requires_a_cause(clock, id_factory):
    s = started(clock, id_factory)
    p = s.position("p1")
    p.hold_start(clock.now())
    clock.advance(10)
    for bad in ("", "   "):
        with pytest.raises(HoldReasonRequired):
            p.hold_end(clock.now(), bad)
    assert snap(s, clock).state == "hold"  # still on hold: a refused end changes nothing
    p.hold_end(clock.now(), "material_shortage")


def test_signals_during_hold_are_ignored(clock, id_factory):
    s = started(clock, id_factory)
    clock.advance(10)
    s.position("p1").hold_start(clock.now())
    clock.advance(5)
    r = sig(s, clock)
    assert r.kind is CycleKind.IGNORED and r.reason == "on_hold"
    assert snap(s, clock).actual_qty == 0


def test_hold_guards(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    with pytest.raises(InvalidTransition):
        p.hold_start(clock.now())  # idle
    p.start(P_A, clock.now())
    with pytest.raises(InvalidTransition):
        p.hold_end(clock.now(), "x")  # not on hold
    p.hold_start(clock.now())
    with pytest.raises(InvalidTransition):
        p.hold_start(clock.now())
    with pytest.raises(HoldActive):
        p.stop(clock.now())
    with pytest.raises(InvalidTransition):
        p.manual_add(clock.now())
    with pytest.raises(InvalidTransition):
        p.start(P_A, clock.now())


def test_hold_excludes_planned_break(id_factory):
    clock = FakeClock(local(11, 50))
    s = make_shift(clock, id_factory, breaks=[win("12:00", "12:30")])
    p = s.position("p1")
    p.start(P_A, clock.now())
    p.hold_start(clock.now())
    clock.advance(60 * 60)  # 11:50 -> 12:50: 30 min of it is the planned break
    v = p.snapshot(clock.now())
    assert v.downtime_s == pytest.approx(30 * 60) and v.alert == AlertLevel.HOLD.value


def test_cycle_after_hold_keeps_pre_hold_progress(clock, id_factory):
    s = started(clock, id_factory)
    p = s.position("p1")
    clock.advance(20)
    p.hold_start(clock.now())
    clock.advance(600)
    p.hold_end(clock.now(), "quality_check")
    clock.advance(0.5)  # inside the debounce window re-armed at resume
    assert sig(s, clock).reason == "debounce"
    clock.advance(9.5)
    r = sig(s, clock)
    assert r.kind is CycleKind.NORMAL and r.tact_s == pytest.approx(30)  # 20 + 10, hold excluded
    assert r.flag is None


def test_end_shift_during_hold_closes_it_with_auto_reason(clock, id_factory):
    s = started(clock, id_factory)
    clock.advance(30)
    s.position("p1").hold_start(clock.now())
    clock.advance(45)
    recs = s.end(clock.now())
    hold = next(r for r in recs if isinstance(r, HoldClosed))
    run = next(r for r in recs if isinstance(r, RunClosed))
    assert hold.reason == "shift_end" and hold.effective_s == 45
    assert run.effective_s == 30 and run.hold_s == 45


def test_restart_during_hold_keeps_hold_and_excludes_outage(clock, id_factory):
    s = started(clock, id_factory)
    p = s.position("p1")
    clock.advance(30)
    sig(s, clock)
    clock.advance(10)
    p.hold_start(clock.now())
    clock.advance(25)
    s.tick(clock.now())
    state = s.export_state()
    cycles = {pid: list(x.cycles) for pid, x in s.positions.items()}
    clock.advance(5000)  # outage
    s2 = ShiftEngine.restore(
        state, s.shift_id, s.profile, [x.cfg for x in s.positions.values()], TZ,
        s._th, s.started, cycles, clock.now(), id_factory, s._limits,
    )
    v = s2.position("p1").snapshot(clock.now())
    assert v.state == "hold" and v.hold_elapsed_s == 25 and v.downtime_s == 25
    assert v.cycle_elapsed_s == 10 and v.actual_qty == 1
    clock.advance(5)
    rec = s2.position("p1").hold_end(clock.now(), "equipment_failure")[0]
    assert rec.effective_s == 30
