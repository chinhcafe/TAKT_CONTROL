"""Per-position state machine and tact arithmetic.

Design notes
------------
* The engine accrues *effective* seconds (real time minus planned breaks) in small
  increments: every public call first runs `_accrue(now)`. Because accrual is
  additive, results do not depend on how often `tick()` is called.
* Only monotonic deltas are trusted (see BreakSchedule.effective_seconds).
* No I/O. Mutating calls return the records the service layer must persist.
* Time buckets while a shift is open (each excludes planned breaks):
    running (operating) | hold (unplanned stop) | changeover | idle.
  Only *running* time raises the cumulative target.
"""

from __future__ import annotations

import math
from datetime import datetime, tzinfo
from typing import Callable

from .alerts import AlertLevel, AlertThresholds, alert_level
from .breaks import BreakSchedule, to_local_naive
from .clock import Instant
from .limits import POLICY_REJECT, SHORT, CycleLimits
from .models import (
    HOLD_REASON_SHIFT_END,
    ActiveHold,
    ActiveRun,
    CycleEntry,
    CycleKind,
    CycleRecord,
    GapClosed,
    GapKind,
    HoldActive,
    HoldClosed,
    HoldOpened,
    HoldReasonRequired,
    IgnoreReason,
    InvalidTransition,
    NothingToUndo,
    PositionConfig,
    PositionSnapshot,
    PositionState,
    ProductSpec,
    Record,
    RunClosed,
    RunOpened,
    ShiftEnded,
)

_EPS = 1e-9
_COUNTED = (CycleKind.NORMAL, CycleKind.MANUAL)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


class PositionEngine:
    def __init__(
        self,
        cfg: PositionConfig,
        shift_id: str,
        schedule: BreakSchedule,
        tz: tzinfo,
        thresholds: AlertThresholds,
        started: Instant,
        new_id: Callable[[], str],
        limits: CycleLimits | None = None,
    ) -> None:
        self.cfg = cfg
        self.shift_id = shift_id
        self._schedule = schedule
        self._tz = tz
        self._th = thresholds
        self._limits = limits or CycleLimits()
        self._new_id = new_id

        self.state = PositionState.IDLE
        self.ended = False
        self._mark: Instant = started
        self.run: ActiveRun | None = None
        self.hold: ActiveHold | None = None

        # shift-level accumulators
        self._closed_units = 0.0  # sum over closed runs of effective_s / target_tact
        self._working_s = 0.0  # effective running time of closed runs
        self._downtime_s = 0.0  # closed holds
        self._changeover_s = 0.0
        self._idle_s = 0.0
        self._break_s = 0.0
        self._run_count = 0
        self.cycles: list[CycleEntry] = []  # counted cycles + rejected-noise marks
        self._chart_version = 1

        # gap (time not running) bookkeeping
        self._gap_start: Instant = started
        self._gap_eff = 0.0
        self._had_run = False

        self._last_accept_mono: float | None = None

    # ------------------------------------------------------------ helpers --
    def set_tunables(self, thresholds: AlertThresholds, limits: CycleLimits) -> None:
        self._th = thresholds
        self._limits = limits
        self._chart_version += 1

    def _local(self, inst: Instant) -> datetime:
        return to_local_naive(inst.utc, self._tz)

    def _accrue(self, now: Instant) -> None:
        if now.mono <= self._mark.mono:
            return  # stale or same-instant event: nothing to add, never move backwards
        eff, brk = self._schedule.effective_seconds(self._mark, now, self._tz)
        self._mark = now
        self._break_s += brk
        if self.state is PositionState.RUNNING and self.run is not None:
            self.run.run_eff += eff
            self.run.cycle_eff += eff
            self.run.break_s += brk
        elif self.state is PositionState.HOLD and self.run is not None and self.hold is not None:
            self.hold.eff += eff
            self.run.hold_s += eff
            self.run.break_s += brk
        else:
            self._gap_eff += eff

    def _check_open(self) -> None:
        if self.ended:
            raise ShiftEnded("shift already ended")

    def on_break(self, now: Instant) -> bool:
        return self._schedule.is_break(self._local(now))

    def _close_gap(self, now: Instant, kind: GapKind) -> list[Record]:
        out: list[Record] = []
        if now.utc > self._gap_start.utc or self._gap_eff > 0:
            out.append(
                GapClosed(
                    gap_id=self._new_id(),
                    shift_id=self.shift_id,
                    position_id=self.cfg.position_id,
                    kind=kind,
                    started_utc=self._gap_start.utc,
                    ended_utc=now.utc,
                    effective_s=self._gap_eff,
                )
            )
        if kind is GapKind.CHANGEOVER:
            self._changeover_s += self._gap_eff
        else:
            self._idle_s += self._gap_eff
        self._gap_eff = 0.0
        return out

    # ----------------------------------------------------------- commands --
    def tick(self, now: Instant) -> None:
        self._accrue(now)

    def start(self, product: ProductSpec, now: Instant) -> list[Record]:
        self._check_open()
        if self.state is not PositionState.IDLE:
            raise InvalidTransition("position already running; stop it before changing product")
        self._accrue(now)
        records = self._close_gap(now, GapKind.CHANGEOVER if self._had_run else GapKind.IDLE)
        self._run_count += 1
        self.run = ActiveRun(
            run_id=self._new_id(),
            run_no=self._run_count,
            product=product,
            started_utc=now.utc,
        )
        self.state = PositionState.RUNNING
        # The Start press is a cycle boundary, so it also arms the debounce window.
        self._last_accept_mono = now.mono
        self._chart_version += 1
        records.append(
            RunOpened(self.run.run_id, self.shift_id, self.cfg.position_id, self.run.run_no, product, now)
        )
        return records

    def _close_run(self, now: Instant) -> list[Record]:
        run = self.run
        assert run is not None
        self._closed_units += run.run_eff / run.product.target_tact_s
        self._working_s += run.run_eff
        rec = RunClosed(
            run_id=run.run_id,
            position_id=self.cfg.position_id,
            at=now,
            effective_s=run.run_eff,
            break_s=run.break_s,
            abandoned_cycle_s=run.cycle_eff,
            hold_s=run.hold_s,
        )
        self.run = None
        self.state = PositionState.IDLE
        self._had_run = True
        self._gap_start = now
        self._gap_eff = 0.0
        return [rec]

    def stop(self, now: Instant) -> list[Record]:
        """Stop the running product. The unfinished cycle is dropped."""
        self._check_open()
        if self.state is PositionState.HOLD:
            raise HoldActive("end the hold (with a cause) first")
        if self.state is not PositionState.RUNNING:
            raise InvalidTransition("position is not running")
        self._accrue(now)
        return self._close_run(now)

    # -- hold (unplanned stop) ------------------------------------------------
    def hold_start(self, now: Instant) -> list[Record]:
        """Pause the running product: the cycle clock freezes, downtime starts."""
        self._check_open()
        if self.state is not PositionState.RUNNING or self.run is None:
            raise InvalidTransition("only a running position can be put on hold")
        self._accrue(now)
        self.hold = ActiveHold(self._new_id(), now.utc)
        self.state = PositionState.HOLD
        return [HoldOpened(self.hold.hold_id, self.shift_id, self.cfg.position_id, self.run.run_id, now)]

    def _close_hold(self, now: Instant, reason: str, note: str) -> HoldClosed:
        hold = self.hold
        assert hold is not None
        self._downtime_s += hold.eff
        rec = HoldClosed(hold.hold_id, self.cfg.position_id, now, hold.eff, reason, note)
        self.hold = None
        self.state = PositionState.RUNNING
        self._last_accept_mono = now.mono  # re-arm debounce: resuming is a boundary too
        return rec

    def hold_end(self, now: Instant, reason: str, note: str = "") -> list[Record]:
        """Resume after a hold. A cause is mandatory."""
        self._check_open()
        if self.state is not PositionState.HOLD:
            raise InvalidTransition("position is not on hold")
        if not reason or not reason.strip():
            raise HoldReasonRequired("a cause is required to end a hold")
        self._accrue(now)
        return [self._close_hold(now, reason.strip(), note.strip())]

    def end_shift(self, now: Instant) -> list[Record]:
        self._check_open()
        self._accrue(now)
        records: list[Record] = []
        if self.state is PositionState.HOLD:
            records.append(self._close_hold(now, HOLD_REASON_SHIFT_END, ""))
        if self.state is PositionState.RUNNING:
            records += self._close_run(now)
        records += self._close_gap(now, GapKind.IDLE)  # trailing gap is idle, not changeover
        self.ended = True
        return records

    # -- signals ----------------------------------------------------------------
    def signal(self, now: Instant) -> list[Record]:
        """A completion signal arrived. Returns a NORMAL or IGNORED cycle record.

        Filter order (cheapest / most certain first):
          not started -> on hold -> planned break -> hard debounce -> plausibility floor.
        The floor check is what removes bursts of noise that are further apart than the
        debounce window: a signal arriving sooner than floor_pct of the target tact after
        the previous boundary is rejected *without* resetting the cycle timer, so the real
        completion signal still measures its tact from the true boundary.
        """
        self._check_open()
        self._accrue(now)
        run = self.run
        if self.state is PositionState.IDLE or run is None:
            return [self._ignored(now, IgnoreReason.NOT_STARTED)]
        if self.state is PositionState.HOLD:
            return [self._ignored(now, IgnoreReason.ON_HOLD)]
        if self.on_break(now):
            return [self._ignored(now, IgnoreReason.ON_BREAK)]
        if (
            self._last_accept_mono is not None
            and now.mono - self._last_accept_mono < self.cfg.debounce_s
        ):
            return [self._ignored(now, IgnoreReason.DEBOUNCE)]

        tact = run.cycle_eff
        target = run.product.target_tact_s
        flag = self._limits.classify(tact, target)
        first_cycle = not any(
            c.valid and c.kind is CycleKind.NORMAL and c.run_id == run.run_id for c in self.cycles
        )
        # The first cycle after Start is measured from the button press, which may be later
        # than the real start of that product, so it is never rejected - only flagged.
        if flag == SHORT and self._limits.short_policy == POLICY_REJECT and not first_cycle:
            rec = CycleRecord(
                uuid=self._new_id(),
                shift_id=self.shift_id,
                run_id=run.run_id,
                position_id=self.cfg.position_id,
                kind=CycleKind.IGNORED,
                at=now,
                tact_s=tact,
                target_tact_s=target,
                reason=IgnoreReason.TOO_SHORT.value,
                flag=SHORT,
            )
            self.cycles.append(
                CycleEntry(rec.uuid, run.run_id, CycleKind.IGNORED, tact, target, now.utc, True, SHORT)
            )
            self._chart_version += 1
            return [rec]

        rec = CycleRecord(
            uuid=self._new_id(),
            shift_id=self.shift_id,
            run_id=run.run_id,
            position_id=self.cfg.position_id,
            kind=CycleKind.NORMAL,
            at=now,
            tact_s=tact,
            target_tact_s=target,
            flag=flag,
        )
        self.cycles.append(CycleEntry(rec.uuid, run.run_id, CycleKind.NORMAL, tact, target, now.utc, True, flag))
        run.cycle_eff = 0.0  # the next cycle starts exactly at this signal
        self._last_accept_mono = now.mono
        self._chart_version += 1
        return [rec]

    def _ignored(self, now: Instant, reason: IgnoreReason) -> CycleRecord:
        return CycleRecord(
            uuid=self._new_id(),
            shift_id=self.shift_id,
            run_id=self.run.run_id if self.run else None,
            position_id=self.cfg.position_id,
            kind=CycleKind.IGNORED,
            at=now,
            reason=reason.value,
        )

    def manual_add(self, now: Instant, restart_cycle: bool = False) -> list[Record]:
        """Count one product without a sensor signal (+1 quantity, no tact value)."""
        self._check_open()
        if self.state is not PositionState.RUNNING or self.run is None:
            raise InvalidTransition("position is not running")
        self._accrue(now)
        run = self.run
        rec = CycleRecord(
            uuid=self._new_id(),
            shift_id=self.shift_id,
            run_id=run.run_id,
            position_id=self.cfg.position_id,
            kind=CycleKind.MANUAL,
            at=now,
            tact_s=None,
            target_tact_s=run.product.target_tact_s,
        )
        self.cycles.append(
            CycleEntry(rec.uuid, run.run_id, CycleKind.MANUAL, None, run.product.target_tact_s, now.utc)
        )
        if restart_cycle:
            run.cycle_eff = 0.0
            self._last_accept_mono = now.mono
        self._chart_version += 1
        return [rec]

    def undo_last(self, now: Instant) -> list[Record]:
        """Cancel the most recent counted cycle (append-only UNDO record).

        If the cancelled cycle belongs to the open run, its tact is merged back into
        the running cycle so the next real signal measures from the previous boundary.
        """
        self._check_open()
        self._accrue(now)
        target = next((c for c in reversed(self.cycles) if c.valid and c.kind in _COUNTED), None)
        if target is None:
            raise NothingToUndo("no counted cycle to undo")
        target.valid = False
        if self.run is not None and target.run_id == self.run.run_id and target.tact_s is not None:
            self.run.cycle_eff += target.tact_s
        self._chart_version += 1
        return [
            CycleRecord(
                uuid=self._new_id(),
                shift_id=self.shift_id,
                run_id=target.run_id,
                position_id=self.cfg.position_id,
                kind=CycleKind.UNDO,
                at=now,
                ref_uuid=target.uuid,
            )
        ]

    # ------------------------------------------------------------- queries --
    def _target_units(self) -> float:
        units = self._closed_units
        if self.run is not None:
            units += self.run.run_eff / self.run.product.target_tact_s
        return units

    def target_qty(self) -> int:
        return math.floor(self._target_units() + _EPS)

    def _counted(self) -> list[CycleEntry]:
        return [c for c in self.cycles if c.valid and c.kind in _COUNTED]

    def actual_qty(self) -> int:
        return len(self._counted())

    def run_tacts(self, only_normal: bool = False) -> list[float]:
        """Timed cycles of the current run. only_normal drops abnormal (flagged) ones."""
        if self.run is None:
            return []
        return [
            c.tact_s
            for c in self._counted()
            if c.run_id == self.run.run_id
            and c.tact_s is not None
            and not (only_normal and c.flag)
        ]

    def operating_s(self) -> float:
        return self._working_s + (self.run.run_eff if self.run else 0.0)

    def downtime_s(self) -> float:
        return self._downtime_s + (self.hold.eff if self.hold else 0.0)

    def chart_points(self, limit: int | None = None) -> list[dict]:
        """Valid timed cycles of the whole shift, oldest first (x = order of completion)."""
        timed = [c for c in self._counted() if c.tact_s is not None]
        pts = [
            {
                "n": i + 1,
                "tact_s": c.tact_s,
                "target_tact_s": c.target_tact_s,
                "floor_s": self._limits.floor_s(c.target_tact_s),
                "ceiling_s": self._limits.ceiling_s(c.target_tact_s),
                "ok": c.tact_s <= c.target_tact_s + _EPS,
                "flag": c.flag,
                "at": _iso(c.at_utc),
            }
            for i, c in enumerate(timed)
        ]
        return pts[-limit:] if limit else pts

    def noise_points(self, limit: int | None = None) -> list[dict]:
        """Rejected noise marks, positioned between two valid cycles (`after_n`)."""
        out: list[dict] = []
        n = 0
        for c in self.cycles:
            if not c.valid:
                continue
            if c.kind in _COUNTED:
                if c.tact_s is not None:
                    n += 1
            elif c.kind is CycleKind.IGNORED:
                out.append({"after_n": n, "tact_s": c.tact_s, "at": _iso(c.at_utc)})
        return out[-limit:] if limit else out

    def chart_version(self) -> int:
        return self._chart_version

    def snapshot(self, now: Instant) -> PositionSnapshot:
        self._accrue(now)
        run = self.run
        brk = self.on_break(now)
        brk_left = self._schedule.remaining_seconds(self._local(now)) if brk else None

        # single pass over the shift's cycles (snapshot runs several times per second)
        run_id = run.run_id if run else None
        a_qty = abnormal = noise = 0
        last = None
        all_t: list[float] = []
        norm_t: list[float] = []
        for c in self.cycles:
            if not c.valid:
                continue
            if c.kind is CycleKind.IGNORED:
                noise += 1
                continue
            a_qty += 1
            if c.flag:
                abnormal += 1
            if c.tact_s is not None:
                last = c
                if c.run_id == run_id:
                    all_t.append(c.tact_s)
                    if not c.flag:
                        norm_t.append(c.tact_s)
        avg_all = sum(all_t) / len(all_t) if all_t else None
        worker = sum(norm_t) / len(norm_t) if norm_t else None

        if run is None:
            alert = AlertLevel.IDLE
            remaining = pct = None
            elapsed = 0.0
            late = 0.0
            target = None
            tact_diff = None
            floor = ceil = None
        else:
            target = run.product.target_tact_s
            elapsed = run.cycle_eff
            remaining = target - elapsed
            pct = min(1.0, max(0.0, remaining / target))
            late = max(0.0, -remaining)
            if self.state is PositionState.HOLD:
                alert = AlertLevel.HOLD
            elif brk:
                alert = AlertLevel.BREAK
            else:
                alert = alert_level(remaining, target, self._th)
            tact_diff = (worker - target) if worker is not None else None
            floor, ceil = self._limits.floor_s(target), self._limits.ceiling_s(target)

        t_qty = self.target_qty()
        changeover = self._changeover_s + (self._gap_eff if run is None and self._had_run else 0.0)
        return PositionSnapshot(
            position_id=self.cfg.position_id,
            name=self.cfg.name,
            state=self.state.value,
            alert=alert.value,
            on_break=brk,
            break_remaining_s=brk_left,
            product_code=run.product.code if run else None,
            product_name=run.product.name if run else None,
            target_tact_s=target,
            cycle_elapsed_s=elapsed,
            remaining_s=remaining,
            remaining_pct=pct,
            late_s=late,
            target_qty=t_qty,
            actual_qty=a_qty,
            qty_diff=a_qty - t_qty,
            worker_cycle_s=worker,
            tact_diff_s=tact_diff,
            avg_tact_s=avg_all,
            last_tact_s=last.tact_s if last else None,
            last_tact_ok=(last.tact_s <= last.target_tact_s + _EPS) if last else None,
            last_flag=last.flag if last else None,
            changeover_s=changeover,
            had_run=self._had_run,
            operating_s=self.operating_s(),
            downtime_s=self.downtime_s(),
            hold_elapsed_s=self.hold.eff if self.hold else None,
            floor_s=floor,
            ceiling_s=ceil,
            abnormal_count=abnormal,
            noise_count=noise,
            chart_version=self._chart_version,
        )

    # ---------------------------------------------------- crash recovery --
    def export_state(self) -> dict:
        run = self.run
        hold = self.hold
        return {
            "position_id": self.cfg.position_id,
            "state": self.state.value,
            "run": None
            if run is None
            else {
                "run_id": run.run_id,
                "run_no": run.run_no,
                "product": {
                    "code": run.product.code,
                    "name": run.product.name,
                    "target_tact_s": run.product.target_tact_s,
                },
                "started_utc": _iso(run.started_utc),
                "run_eff": run.run_eff,
                "cycle_eff": run.cycle_eff,
                "break_s": run.break_s,
                "hold_s": run.hold_s,
            },
            "hold": None
            if hold is None
            else {"hold_id": hold.hold_id, "started_utc": _iso(hold.started_utc), "eff": hold.eff},
            "closed_units": self._closed_units,
            "working_s": self._working_s,
            "downtime_s": self._downtime_s,
            "changeover_s": self._changeover_s,
            "idle_s": self._idle_s,
            "break_s": self._break_s,
            "run_count": self._run_count,
            "gap_eff": self._gap_eff,
            "gap_start_utc": _iso(self._gap_start.utc),
            "had_run": self._had_run,
        }

    @classmethod
    def restore(
        cls,
        state: dict,
        cfg: PositionConfig,
        shift_id: str,
        schedule: BreakSchedule,
        tz: tzinfo,
        thresholds: AlertThresholds,
        cycles: list[CycleEntry],
        now: Instant,
        new_id: Callable[[], str],
        limits: CycleLimits | None = None,
    ) -> "PositionEngine":
        """Rebuild after a restart. Time between the last checkpoint and `now` is NOT counted."""
        eng = cls(cfg, shift_id, schedule, tz, thresholds, now, new_id, limits)
        eng.state = PositionState(state["state"])
        r = state["run"]
        if r is not None:
            eng.run = ActiveRun(
                run_id=r["run_id"],
                run_no=r["run_no"],
                product=ProductSpec(**r["product"]),
                started_utc=datetime.fromisoformat(r["started_utc"]),
                run_eff=r["run_eff"],
                cycle_eff=r["cycle_eff"],
                break_s=r["break_s"],
                hold_s=r.get("hold_s", 0.0),
            )
        h = state.get("hold")
        if h is not None:
            eng.hold = ActiveHold(h["hold_id"], datetime.fromisoformat(h["started_utc"]), h["eff"])
        eng._closed_units = state["closed_units"]
        eng._working_s = state["working_s"]
        eng._downtime_s = state.get("downtime_s", 0.0)
        eng._changeover_s = state["changeover_s"]
        eng._idle_s = state["idle_s"]
        eng._break_s = state["break_s"]
        eng._run_count = state["run_count"]
        eng._gap_eff = state["gap_eff"]
        eng._gap_start = Instant(now.mono, datetime.fromisoformat(state["gap_start_utc"]))
        eng._had_run = state["had_run"]
        eng.cycles = list(cycles)
        eng._last_accept_mono = now.mono  # monotonic values do not survive a restart
        return eng
