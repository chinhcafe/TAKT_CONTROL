"""Engine tests with a fake clock. Time is advanced explicitly; nothing sleeps."""

from __future__ import annotations

import pytest

from tactmon.core.alerts import AlertLevel
from tactmon.core.clock import FakeClock
from tactmon.core.limits import CycleLimits
from tactmon.core.models import (
    CycleKind,
    GapClosed,
    GapKind,
    InvalidProduct,
    InvalidTransition,
    NothingToUndo,
    ProductSpec,
    RunClosed,
    ShiftEnded,
)
from tactmon.core.shift import ShiftEngine

from conftest import P_A, P_B, TZ, local, make_shift, win


def sig(shift, clock, pos="p1"):
    return shift.position(pos).signal(clock.now())[0]


def snap(shift, clock, pos="p1"):
    return shift.position(pos).snapshot(clock.now())


# ------------------------------------------------------------ basic flow ---
def test_basic_counts_tact_and_diffs(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    p.start(P_A, clock.now())

    clock.advance(30)
    r = sig(s, clock)
    assert r.kind is CycleKind.NORMAL and r.tact_s == 30 and r.target_tact_s == 30

    clock.advance(25)
    r = sig(s, clock)
    assert r.tact_s == 25

    v = snap(s, clock)
    assert v.actual_qty == 2
    assert v.target_qty == 1  # floor(55 / 30)
    assert v.qty_diff == 1
    assert v.avg_tact_s == 27.5
    assert v.tact_diff_s == pytest.approx(-2.5)
    assert v.last_tact_ok is True


def test_next_cycle_starts_exactly_at_signal(clock, id_factory):
    s = make_shift(clock, id_factory)
    s.position("p1").start(P_A, clock.now())
    clock.advance(10)
    sig(s, clock)
    v = snap(s, clock)
    assert v.cycle_elapsed_s == 0 and v.remaining_pct == 1.0 and v.alert == AlertLevel.OK.value
    clock.advance(12)
    assert snap(s, clock).cycle_elapsed_s == 12


def test_target_is_zero_at_start_and_floor_of_sum(clock, id_factory):
    s = make_shift(clock, id_factory)
    s.position("p1").start(P_A, clock.now())
    assert snap(s, clock).target_qty == 0
    clock.advance(29.9)
    assert snap(s, clock).target_qty == 0
    clock.advance(0.1)
    assert snap(s, clock).target_qty == 1


# ------------------------------------------------------------ breaks -------
def test_break_freezes_cycle_and_resumes(id_factory):
    clock = FakeClock(local(11, 59, 40))
    s = make_shift(clock, id_factory, breaks=[win("12:00", "12:30")])
    s.position("p1").start(P_A, clock.now())

    clock.advance(20)  # 12:00:00 -> break begins
    v = snap(s, clock)
    assert v.on_break and v.alert == AlertLevel.BREAK.value
    assert v.break_remaining_s == 1800 and v.cycle_elapsed_s == 20

    clock.advance(1000)
    v = snap(s, clock)
    assert v.cycle_elapsed_s == 20 and v.break_remaining_s == 800 and v.target_qty == 0

    clock.advance(800 + 10)  # break over, 10 s of work
    v = snap(s, clock)
    assert not v.on_break and v.cycle_elapsed_s == 30 and v.target_qty == 1
    assert sig(s, clock).tact_s == 30  # remainder of the interrupted cycle was kept


def test_break_across_midnight_in_engine(id_factory):
    clock = FakeClock(local(23, 0))
    s = make_shift(clock, id_factory, breaks=[win("23:30", "00:15")])
    s.position("p1").start(P_B, clock.now())  # 60 s tact

    clock.advance(30 * 60)  # 23:30
    assert snap(s, clock).on_break
    clock.advance(45 * 60)  # 00:15 next day
    v = snap(s, clock)
    assert not v.on_break and v.cycle_elapsed_s == 1800
    clock.advance(10)
    v = snap(s, clock)
    assert v.cycle_elapsed_s == 1810 and v.target_qty == 30  # floor(1810 / 60)


def test_break_only_counts_after_shift_start(id_factory):
    # shift starts at 23:40, i.e. 10 min into the 23:30-00:15 break
    clock = FakeClock(local(23, 40))
    s = make_shift(clock, id_factory, breaks=[win("23:30", "00:15")])
    p = s.position("p1")
    p.start(P_A, clock.now())
    v = snap(s, clock)
    assert v.on_break and v.break_remaining_s == 35 * 60
    clock.advance(35 * 60)
    assert snap(s, clock).cycle_elapsed_s == 0  # only break time passed
    clock.advance(30)
    assert snap(s, clock).target_qty == 1


def test_ticks_do_not_change_result(id_factory):
    def run(with_ticks: bool) -> float:
        clock = FakeClock(local(11, 59, 0))
        s = make_shift(clock, id_factory, breaks=[win("12:00", "12:30")])
        s.position("p1").start(P_B, clock.now())
        for _ in range(60 * 45):  # 45 minutes in 1 s steps
            clock.advance(1)
            if with_ticks:
                s.tick(clock.now())
        return s.position("p1").snapshot(clock.now()).cycle_elapsed_s

    assert run(True) == pytest.approx(run(False)) == pytest.approx(45 * 60 - 30 * 60)  # 45 min elapsed minus the 30 min break


def test_wall_clock_step_does_not_change_durations(clock, id_factory):
    s = make_shift(clock, id_factory)
    s.position("p1").start(P_B, clock.now())
    clock.advance(10)
    s.tick(clock.now())
    clock.jump_wall(86400)  # NTP step: one day forward
    clock.advance(10)
    assert snap(s, clock).cycle_elapsed_s == pytest.approx(20)


# ------------------------------------------------- product change / gaps ---
def test_change_product_mid_shift(clock, id_factory):
    s2, clock2 = make_shift(clock, id_factory), clock
    p2 = s2.position("p1")
    p2.start(P_A, clock2.now())  # tact 30
    clock2.advance(20)
    sig(s2, clock2)
    clock2.advance(25)  # 45 s on product A in total; 25 s unfinished cycle
    recs = p2.stop(clock2.now())
    closed = next(r for r in recs if isinstance(r, RunClosed))
    assert closed.effective_s == 45 and closed.abandoned_cycle_s == 25

    v = p2.snapshot(clock2.now())
    assert v.state == "idle" and v.alert == AlertLevel.IDLE.value and v.product_code is None
    assert v.actual_qty == 1 and v.target_qty == 1  # floor(1.5)

    clock2.advance(100)  # changeover: must not raise the target
    v = p2.snapshot(clock2.now())
    assert v.target_qty == 1 and v.changeover_s == 100

    recs = p2.start(P_B, clock2.now())
    gap = next(r for r in recs if isinstance(r, GapClosed))
    assert gap.kind is GapKind.CHANGEOVER and gap.effective_s == 100

    clock2.advance(90)  # 1.5 units of B (60 s tact) -> total 3.0 units
    v = p2.snapshot(clock2.now())
    assert v.target_qty == 3  # sum then floor: 1.5 + 1.5; per-run floors would give 2
    assert v.target_tact_s == 60 and v.product_code == "B"
    assert v.changeover_s == 100
    assert v.avg_tact_s is None  # fresh run, no cycles yet
    clock2.advance(60)
    sig(s2, clock2)
    v = p2.snapshot(clock2.now())
    assert v.actual_qty == 2  # cumulative across products
    assert [pt["target_tact_s"] for pt in p2.chart_points()] == [30, 60]  # step line data


def test_first_start_gap_is_idle_not_changeover(clock, id_factory):
    s = make_shift(clock, id_factory)
    clock.advance(40)
    recs = s.position("p1").start(P_A, clock.now())
    gap = next(r for r in recs if isinstance(r, GapClosed))
    assert gap.kind is GapKind.IDLE and gap.effective_s == 40
    assert snap(s, clock).changeover_s == 0
    assert snap(s, clock).target_qty == 0


def test_end_shift_closes_run_and_trailing_gap(clock, id_factory):
    s = make_shift(clock, id_factory, positions=("p1", "p2"))
    s.position("p1").start(P_A, clock.now())
    clock.advance(50)
    recs = s.end(clock.now())
    closed = [r for r in recs if isinstance(r, RunClosed)]
    assert len(closed) == 1 and closed[0].effective_s == 50
    idle = [r for r in recs if isinstance(r, GapClosed) and r.position_id == "p2"]
    assert idle and idle[0].kind is GapKind.IDLE and idle[0].effective_s == 50
    with pytest.raises(ShiftEnded):
        s.end(clock.now())
    with pytest.raises(ShiftEnded):
        s.position("p1").signal(clock.now())


def test_positions_are_independent(clock, id_factory):
    s = make_shift(clock, id_factory, positions=("p1", "p2"))
    s.position("p1").start(P_A, clock.now())
    clock.advance(30)
    s.position("p2").start(P_B, clock.now())
    clock.advance(30)
    sig(s, clock, "p1")
    assert snap(s, clock, "p1").actual_qty == 1 and snap(s, clock, "p2").actual_qty == 0
    assert snap(s, clock, "p2").cycle_elapsed_s == 30 and snap(s, clock, "p2").target_tact_s == 60


# ------------------------------------------------------- ignored signals ---
def test_signal_before_start_and_after_stop_ignored(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    clock.advance(5)
    r = sig(s, clock)
    assert r.kind is CycleKind.IGNORED and r.reason == "not_started" and r.run_id is None
    p.start(P_A, clock.now())
    clock.advance(5)
    p.stop(clock.now())
    clock.advance(5)
    assert sig(s, clock).reason == "not_started"
    assert snap(s, clock).actual_qty == 0


def test_signal_during_break_ignored(id_factory):
    clock = FakeClock(local(12, 0, 10))
    s = make_shift(clock, id_factory, breaks=[win("12:00", "12:30")])
    s.position("p1").start(P_A, clock.now())
    clock.advance(60)
    r = sig(s, clock)
    assert r.kind is CycleKind.IGNORED and r.reason == "on_break"
    assert snap(s, clock).actual_qty == 0


def test_late_signal_gives_overdue_then_records_long_tact(clock, id_factory):
    s = make_shift(clock, id_factory)
    s.position("p1").start(P_A, clock.now())
    clock.advance(42)
    v = snap(s, clock)
    assert v.alert == AlertLevel.OVERDUE.value
    assert v.late_s == 12 and v.remaining_pct == 0 and v.remaining_s == -12
    r = sig(s, clock)
    assert r.tact_s == 42
    v = snap(s, clock)
    assert v.last_tact_ok is False and v.late_s == 0 and v.tact_diff_s == pytest.approx(12)


def test_alert_levels_progress_with_time(clock, id_factory):
    s = make_shift(clock, id_factory)
    s.position("p1").start(ProductSpec("L", "Long", 120), clock.now())
    seen = []
    for _ in range(125):
        clock.advance(1)
        seen.append(snap(s, clock).alert)
    first = {lvl: seen.index(lvl) + 1 for lvl in ("orange", "red", "overdue")}
    assert first == {"orange": 100, "red": 115, "overdue": 120}


# -------------------------------------------------------------- debounce ---
def test_debounce(clock, id_factory):
    s = make_shift(clock, id_factory, debounce=1.0, limits=CycleLimits(floor_pct=0))
    s.position("p1").start(P_A, clock.now())
    clock.advance(0.5)
    assert sig(s, clock).reason == "debounce"  # right after Start
    clock.advance(30)
    assert sig(s, clock).kind is CycleKind.NORMAL
    clock.advance(0.4)
    assert sig(s, clock).reason == "debounce"
    clock.advance(0.6)  # exactly 1.0 s since the accepted one -> accepted
    assert sig(s, clock).kind is CycleKind.NORMAL
    assert snap(s, clock).actual_qty == 2


def test_debounce_is_per_position(clock, id_factory):
    s = make_shift(clock, id_factory, positions=("p1", "p2"), debounce=2.0)
    for pid in ("p1", "p2"):
        s.position(pid).start(P_A, clock.now())
    clock.advance(30)
    assert sig(s, clock, "p1").kind is CycleKind.NORMAL
    assert sig(s, clock, "p2").kind is CycleKind.NORMAL  # p2 not affected by p1's signal


def test_stale_signal_timestamp_is_tolerated(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    p.start(P_A, clock.now())
    clock.advance(30)
    early = clock.at(-0.2)  # edge captured by the source just before a tick moved time on
    s.tick(clock.now())
    r = p.signal(early)[0]
    assert r.kind is CycleKind.NORMAL and r.tact_s == pytest.approx(30)


# ------------------------------------------------------ undo / manual -------
def test_undo_last_merges_cycle_back(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    p.start(P_A, clock.now())
    clock.advance(30)
    first = sig(s, clock)
    clock.advance(10)
    rec = p.undo_last(clock.now())[0]
    assert rec.kind is CycleKind.UNDO and rec.ref_uuid == first.uuid
    v = snap(s, clock)
    assert v.actual_qty == 0 and v.avg_tact_s is None
    assert v.cycle_elapsed_s == 40  # 30 + 10 merged
    clock.advance(5)
    assert sig(s, clock).tact_s == 45
    with pytest.raises(NothingToUndo):
        make_shift(clock, id_factory).position("p1").undo_last(clock.now())


def test_undo_twice_undoes_earlier_cycle(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    p.start(P_A, clock.now())
    for _ in range(3):
        clock.advance(30)
        sig(s, clock)
    p.undo_last(clock.now())
    p.undo_last(clock.now())
    assert snap(s, clock).actual_qty == 1
    assert [pt["n"] for pt in p.chart_points()] == [1]


def test_manual_add_counts_without_tact_or_reset(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    with pytest.raises(InvalidTransition):
        p.manual_add(clock.now())
    p.start(P_A, clock.now())
    clock.advance(20)
    rec = p.manual_add(clock.now())[0]
    assert rec.kind is CycleKind.MANUAL and rec.tact_s is None
    v = snap(s, clock)
    assert v.actual_qty == 1 and v.avg_tact_s is None and v.cycle_elapsed_s == 20
    p.undo_last(clock.now())  # manual can be undone; nothing to merge
    assert snap(s, clock).actual_qty == 0 and snap(s, clock).cycle_elapsed_s == 20


def test_manual_add_can_restart_cycle(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    p.start(P_A, clock.now())
    clock.advance(20)
    p.manual_add(clock.now(), restart_cycle=True)
    assert snap(s, clock).cycle_elapsed_s == 0


# ----------------------------------------------------------- state errors ---
def test_invalid_transitions_and_product(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    with pytest.raises(InvalidTransition):
        p.stop(clock.now())
    p.start(P_A, clock.now())
    with pytest.raises(InvalidTransition):
        p.start(P_B, clock.now())
    with pytest.raises(InvalidProduct):
        ProductSpec("X", "bad", 0)
    with pytest.raises(KeyError):
        s.position("nope")


# --------------------------------------------------------------- recovery ---
def _restore(s: ShiftEngine, clock: FakeClock, id_factory, outage_s: float) -> ShiftEngine:
    state = s.export_state()
    cycles = {pid: list(p.cycles) for pid, p in s.positions.items()}
    clock.advance(outage_s)  # process is dead for this long
    return ShiftEngine.restore(
        state, s.shift_id, s.profile, [p.cfg for p in s.positions.values()], TZ,
        s._th, s.started, cycles, clock.now(), id_factory,
    )


def test_restart_does_not_count_outage(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    p.start(P_A, clock.now())
    clock.advance(30)
    sig(s, clock)
    clock.advance(12)
    s.tick(clock.now())

    s2 = _restore(s, clock, id_factory, outage_s=3600)
    v = s2.position("p1").snapshot(clock.now())
    assert v.cycle_elapsed_s == 12  # the 1 h outage is excluded
    assert v.actual_qty == 1 and v.target_qty == 1 and v.product_code == "A"
    assert v.avg_tact_s == 30

    clock.advance(18)
    r = s2.position("p1").signal(clock.now())[0]
    assert r.kind is CycleKind.NORMAL and r.tact_s == pytest.approx(30)
    assert s2.position("p1").snapshot(clock.now()).actual_qty == 2


def test_restart_while_idle_does_not_count_outage_as_changeover(clock, id_factory):
    s = make_shift(clock, id_factory)
    p = s.position("p1")
    p.start(P_A, clock.now())
    clock.advance(10)
    p.stop(clock.now())
    clock.advance(5)
    s.tick(clock.now())

    s2 = _restore(s, clock, id_factory, outage_s=7200)
    assert s2.position("p1").snapshot(clock.now()).changeover_s == 5
    clock.advance(20)
    recs = s2.position("p1").start(P_B, clock.now())
    gap = next(r for r in recs if isinstance(r, GapClosed))
    assert gap.kind is GapKind.CHANGEOVER and gap.effective_s == 25


def test_restart_can_undo_cycle_from_before_crash(clock, id_factory):
    s = make_shift(clock, id_factory)
    s.position("p1").start(P_A, clock.now())
    clock.advance(30)
    sig(s, clock)
    s2 = _restore(s, clock, id_factory, outage_s=60)
    s2.position("p1").undo_last(clock.now())
    assert s2.position("p1").snapshot(clock.now()).actual_qty == 0
