from __future__ import annotations

import itertools
from datetime import datetime, time, timedelta, timezone

import pytest

from tactmon.core.alerts import AlertThresholds
from tactmon.core.breaks import BreakWindow
from tactmon.core.clock import FakeClock
from tactmon.core.models import PositionConfig, ProductSpec, ShiftProfile
from tactmon.core.shift import ShiftEngine

TZ = timezone(timedelta(hours=7))  # fixed offset: deterministic, no tzdata needed


def local(h: int, m: int = 0, s: int = 0, day: int = 1) -> datetime:
    """Aware UTC datetime for a local (UTC+7) wall time on 2026-03-<day>."""
    return datetime(2026, 3, day, h, m, s, tzinfo=TZ).astimezone(timezone.utc)


def win(start: str, end: str) -> BreakWindow:
    sh, sm = map(int, start.split(":"))
    eh, em = map(int, end.split(":"))
    return BreakWindow(time(sh, sm), time(eh, em))


@pytest.fixture
def id_factory():
    counter = itertools.count(1)
    return lambda: f"id{next(counter)}"


P_A = ProductSpec("A", "Product A", 30.0)
P_B = ProductSpec("B", "Product B", 60.0)


def make_shift(clock: FakeClock, id_factory, breaks=(), positions=("p1",), debounce=1.0, th=None, limits=None):
    profile = ShiftProfile("Ca test", tuple(breaks))
    cfgs = [PositionConfig(p, p.upper(), debounce) for p in positions]
    return ShiftEngine(
        "shift1", profile, cfgs, TZ, th or AlertThresholds(), clock.now(), id_factory, limits
    )


@pytest.fixture
def clock():
    return FakeClock(local(8, 0, 0))
