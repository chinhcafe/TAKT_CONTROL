"""Alert thresholds for the remaining-time bar."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class AlertLevel(str, Enum):
    OK = "ok"  # green
    ORANGE = "orange"
    RED = "red"
    OVERDUE = "overdue"  # no signal after the target tact elapsed
    BREAK = "break"  # clock frozen
    IDLE = "idle"  # no product running
    HOLD = "hold"  # paused by the worker (equipment failure / waiting); clock frozen


@dataclass(frozen=True, slots=True)
class AlertThresholds:
    orange_s: float = 20.0
    red_s: float = 5.0
    # For short tacts the absolute thresholds are capped to a fraction of the tact,
    # otherwise the bar would be permanently red.
    orange_max_frac: float = 0.40
    red_max_frac: float = 0.15

    def effective(self, target_tact: float) -> tuple[float, float]:
        return (
            min(self.orange_s, self.orange_max_frac * target_tact),
            min(self.red_s, self.red_max_frac * target_tact),
        )


def alert_level(remaining: float, target_tact: float, th: AlertThresholds) -> AlertLevel:
    """Level for the running cycle. `remaining` = target_tact - effective elapsed."""
    orange, red = th.effective(target_tact)
    if remaining <= 0:
        return AlertLevel.OVERDUE
    if remaining <= red:
        return AlertLevel.RED
    if remaining <= orange:
        return AlertLevel.ORANGE
    return AlertLevel.OK
