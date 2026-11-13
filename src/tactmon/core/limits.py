"""Plausibility band for a cycle, expressed as a percentage of the target tact.

A cycle outside [floor, ceiling] is *abnormal*:
  * too short  -> most likely electrical noise / double trigger,
  * too long   -> a stall that was not declared as a hold (waiting, distraction).

Abnormal cycles are excluded from the "worker cycle" average. Too-short ones are, by
default, rejected outright (not counted, cycle timer not reset) - see `short_policy`.
"""

from __future__ import annotations

from dataclasses import dataclass

SHORT = "short"
LONG = "long"

POLICY_REJECT = "reject"  # signal ignored as noise; the real signal still measures from the true boundary
POLICY_FLAG = "flag"  # signal counted but flagged abnormal


@dataclass(frozen=True, slots=True)
class CycleLimits:
    floor_pct: float = 30.0  # below this % of target tact = too short. 0 disables.
    ceiling_pct: float = 200.0  # above this % of target tact = too long.
    short_policy: str = POLICY_REJECT

    def __post_init__(self) -> None:
        if self.floor_pct < 0 or self.ceiling_pct <= 0:
            raise ValueError("limits must be positive")
        if self.floor_pct >= self.ceiling_pct:
            raise ValueError("floor_pct must be below ceiling_pct")
        if self.short_policy not in (POLICY_REJECT, POLICY_FLAG):
            raise ValueError(f"short_policy must be {POLICY_REJECT!r} or {POLICY_FLAG!r}")

    def floor_s(self, target_tact: float) -> float:
        return target_tact * self.floor_pct / 100.0

    def ceiling_s(self, target_tact: float) -> float:
        return target_tact * self.ceiling_pct / 100.0

    def classify(self, tact: float, target_tact: float) -> str | None:
        if tact < self.floor_s(target_tact) - 1e-9:
            return SHORT
        if tact > self.ceiling_s(target_tact) + 1e-9:
            return LONG
        return None
