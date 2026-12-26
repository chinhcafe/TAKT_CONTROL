"""Injectable clock.

All durations inside the process are measured on the monotonic clock (immune to
NTP steps / manual clock changes). The wall clock (UTC) is carried alongside only
for (a) storing timestamps and (b) deciding which break windows apply.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Instant:
    """A point in time: monotonic seconds + the wall-clock UTC reading at that moment."""

    mono: float
    utc: datetime  # timezone-aware, UTC

    def __post_init__(self) -> None:
        if self.utc.tzinfo is None:
            raise ValueError("Instant.utc must be timezone-aware")


def iso_utc(dt: datetime) -> str:
    """Canonical wire/storage format: ISO-8601 UTC with millisecond precision, e.g. 2026-03-01T01:00:00.000Z."""
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(text: str) -> datetime:
    # Python 3.10 fromisoformat() rejects the "Z" suffix that iso_utc() writes (3.11+ accepts it).
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text).astimezone(timezone.utc)


class Clock(Protocol):
    def now(self) -> Instant: ...


class SystemClock:
    def now(self) -> Instant:
        return Instant(time.monotonic(), datetime.now(timezone.utc))


class ScaledClock:
    """Dev-only clock running `speed` times faster than real time (demo / screenshots).

    The wall clock starts at `start_utc` (so break windows can be reached quickly).
    Never use in production: SystemClock is the only production clock.
    """

    def __init__(self, speed: float = 1.0, start_utc: datetime | None = None) -> None:
        if speed <= 0:
            raise ValueError("speed must be > 0")
        self.speed = float(speed)
        self._real0 = time.monotonic()
        self._mono0 = 1000.0
        self._utc0 = (start_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)

    def now(self) -> Instant:
        elapsed = (time.monotonic() - self._real0) * self.speed
        return Instant(self._mono0 + elapsed, self._utc0 + timedelta(seconds=elapsed))


class FakeClock:
    """Deterministic clock for tests and the dev simulator."""

    def __init__(self, start_utc: datetime, start_mono: float = 1000.0) -> None:
        if start_utc.tzinfo is None:
            raise ValueError("start_utc must be timezone-aware")
        self._utc = start_utc.astimezone(timezone.utc)
        self._mono = start_mono

    def now(self) -> Instant:
        return Instant(self._mono, self._utc)

    def advance(self, seconds: float) -> Instant:
        if seconds < 0:
            raise ValueError("cannot go back in time")
        self._mono += seconds
        self._utc += timedelta(seconds=seconds)
        return self.now()

    def jump_wall(self, seconds: float) -> None:
        """Simulate an NTP step: wall clock moves, monotonic clock does not."""
        self._utc += timedelta(seconds=seconds)

    def at(self, mono_offset: float = 0.0) -> Instant:
        """Instant `mono_offset` seconds from now, without moving the clock."""
        return Instant(self._mono + mono_offset, self._utc + timedelta(seconds=mono_offset))
