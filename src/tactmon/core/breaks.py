"""Break (rest) windows and effective-time arithmetic.

Break windows are defined as local time-of-day ranges and may cross midnight
(e.g. 23:30-00:15). Intervals are start-inclusive, end-exclusive.
Overlapping/adjacent windows are merged so no second is counted twice.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Iterable, Sequence

from .clock import Instant

MAX_BREAKS_PER_PROFILE = 3
_DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class BreakWindow:
    start: time
    end: time
    label: str = ""

    def __post_init__(self) -> None:
        if self.start == self.end:
            raise ValueError("break window must have non-zero length (start == end)")

    @property
    def length(self) -> timedelta:
        s = timedelta(hours=self.start.hour, minutes=self.start.minute, seconds=self.start.second)
        e = timedelta(hours=self.end.hour, minutes=self.end.minute, seconds=self.end.second)
        return (e - s) % _DAY  # wraps past midnight


def parse_hhmm(text: str) -> time:
    h, m = text.strip().split(":")[:2]
    return time(int(h), int(m))


def to_local_naive(utc: datetime, tz: tzinfo) -> datetime:
    return utc.astimezone(tz).replace(tzinfo=None)


class BreakSchedule:
    def __init__(self, windows: Iterable[BreakWindow] = ()) -> None:
        self.windows: tuple[BreakWindow, ...] = tuple(windows)
        if len(self.windows) > MAX_BREAKS_PER_PROFILE:
            raise ValueError(f"at most {MAX_BREAKS_PER_PROFILE} break windows per profile")

    def _merged(self, lo: datetime, hi: datetime) -> list[tuple[datetime, datetime]]:
        """Merged break intervals intersecting [lo, hi) (local naive datetimes)."""
        occ: list[tuple[datetime, datetime]] = []
        d: date = lo.date() - _DAY
        last: date = hi.date()
        while d <= last:
            for w in self.windows:
                s = datetime.combine(d, w.start)
                e = s + w.length
                if e > lo and s < hi:
                    occ.append((s, e))
            d += _DAY
        occ.sort()
        merged: list[tuple[datetime, datetime]] = []
        for s, e in occ:
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        return merged

    def overlap_seconds(self, start: datetime, end: datetime) -> float:
        """Seconds of [start, end) (local naive) that fall inside a break."""
        if end <= start or not self.windows:
            return 0.0
        total = 0.0
        for s, e in self._merged(start, end):
            total += (min(e, end) - max(s, start)).total_seconds()
        return total

    def is_break(self, t: datetime) -> bool:
        return self.remaining_seconds(t) is not None

    def remaining_seconds(self, t: datetime) -> float | None:
        """Seconds until the current break ends, or None when not on break."""
        if not self.windows:
            return None
        # Query a wide range so chains of adjacent windows merge into one break.
        for s, e in self._merged(t - _DAY, t + 2 * _DAY):
            if s <= t < e:
                return (e - t).total_seconds()
        return None

    def effective_seconds(self, since: Instant, until: Instant, tz: tzinfo) -> tuple[float, float]:
        """Return (effective_seconds, break_seconds) for the monotonic span since..until.

        Duration comes from the monotonic clock. The wall clock only locates the
        span on the day timeline, using the *start* wall reading, so a wall-clock
        step inside the span cannot inflate or shrink the duration.
        """
        dur = until.mono - since.mono
        if dur <= 0:
            return 0.0, 0.0
        start_local = to_local_naive(since.utc, tz)
        brk = self.overlap_seconds(start_local, start_local + timedelta(seconds=dur))
        return dur - brk, brk


def windows_from_pairs(pairs: Sequence[Sequence[str]]) -> list[BreakWindow]:
    return [BreakWindow(parse_hhmm(p[0]), parse_hhmm(p[1])) for p in pairs]
