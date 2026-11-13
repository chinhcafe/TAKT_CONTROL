"""Shift-level container: one shift shared by all positions of a Pi."""

from __future__ import annotations

from datetime import tzinfo
from typing import Callable, Iterable

from .alerts import AlertThresholds
from .clock import Instant
from .limits import CycleLimits
from .models import CycleEntry, PositionConfig, PositionSnapshot, Record, ShiftEnded, ShiftProfile
from .position import PositionEngine


class ShiftEngine:
    def __init__(
        self,
        shift_id: str,
        profile: ShiftProfile,
        positions: Iterable[PositionConfig],
        tz: tzinfo,
        thresholds: AlertThresholds,
        started: Instant,
        new_id: Callable[[], str],
        limits: CycleLimits | None = None,
    ) -> None:
        self.shift_id = shift_id
        self.profile = profile
        self.started = started
        self.ended = False
        self._tz = tz
        self._th = thresholds
        self._limits = limits or CycleLimits()
        self._new_id = new_id
        schedule = profile.schedule()
        self.schedule = schedule
        self.positions: dict[str, PositionEngine] = {
            p.position_id: PositionEngine(p, shift_id, schedule, tz, thresholds, started, new_id, self._limits)
            for p in positions
        }

    def position(self, position_id: str) -> PositionEngine:
        try:
            return self.positions[position_id]
        except KeyError:
            raise KeyError(f"unknown position {position_id!r}") from None

    def set_tunables(self, thresholds: AlertThresholds, limits: CycleLimits) -> None:
        """Apply edited alert thresholds / plausibility limits to the running shift."""
        self._th, self._limits = thresholds, limits
        for p in self.positions.values():
            p.set_tunables(thresholds, limits)

    def tick(self, now: Instant) -> None:
        for p in self.positions.values():
            p.tick(now)

    def end(self, now: Instant) -> list[Record]:
        if self.ended:
            raise ShiftEnded("shift already ended")
        records: list[Record] = []
        for p in self.positions.values():
            records += p.end_shift(now)
        self.ended = True
        return records

    def snapshots(self, now: Instant) -> list[PositionSnapshot]:
        return [p.snapshot(now) for p in self.positions.values()]

    # ---------------------------------------------------- crash recovery --
    def export_state(self) -> dict:
        return {
            "shift_id": self.shift_id,
            "positions": {pid: p.export_state() for pid, p in self.positions.items()},
        }

    @classmethod
    def restore(
        cls,
        state: dict,
        shift_id: str,
        profile: ShiftProfile,
        positions: Iterable[PositionConfig],
        tz: tzinfo,
        thresholds: AlertThresholds,
        started: Instant,
        cycles_by_position: dict[str, list[CycleEntry]],
        now: Instant,
        new_id: Callable[[], str],
        limits: CycleLimits | None = None,
    ) -> "ShiftEngine":
        eng = cls(shift_id, profile, positions, tz, thresholds, started, new_id, limits)
        for pid, p_state in state["positions"].items():
            cfg = eng.positions[pid].cfg
            eng.positions[pid] = PositionEngine.restore(
                p_state, cfg, shift_id, eng.schedule, tz, thresholds,
                cycles_by_position.get(pid, []), now, new_id, limits,
            )
        return eng
