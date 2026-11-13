from datetime import datetime, time

import pytest

from tactmon.core.breaks import BreakSchedule, BreakWindow

from conftest import win


def dt(h, m=0, s=0, day=1):
    return datetime(2026, 3, day, h, m, s)


def test_overlap_simple():
    sch = BreakSchedule([win("12:00", "12:30")])
    assert sch.overlap_seconds(dt(11), dt(13)) == 1800
    assert sch.overlap_seconds(dt(12, 10), dt(12, 20)) == 600
    assert sch.overlap_seconds(dt(8), dt(11)) == 0


def test_boundaries_start_inclusive_end_exclusive():
    sch = BreakSchedule([win("12:00", "12:30")])
    assert sch.is_break(dt(12, 0, 0))
    assert not sch.is_break(dt(12, 30, 0))
    assert sch.is_break(dt(12, 29, 59))


def test_break_crossing_midnight():
    sch = BreakSchedule([win("23:30", "00:15")])
    assert sch.is_break(dt(23, 45))
    assert sch.is_break(dt(0, 10, day=2))
    assert not sch.is_break(dt(0, 15, day=2))
    assert not sch.is_break(dt(23, 0))
    # span covering the whole break from the evening of day 1 to the morning of day 2
    assert sch.overlap_seconds(dt(22), dt(2, day=2)) == 45 * 60
    # span that starts inside the post-midnight part
    assert sch.overlap_seconds(dt(0, 5, day=2), dt(1, day=2)) == 10 * 60
    # span that starts inside the pre-midnight part
    assert sch.overlap_seconds(dt(23, 40), dt(23, 59)) == 19 * 60


def test_remaining_across_midnight():
    sch = BreakSchedule([win("23:30", "00:15")])
    assert sch.remaining_seconds(dt(23, 45)) == 30 * 60
    assert sch.remaining_seconds(dt(0, 10, day=2)) == 5 * 60
    assert sch.remaining_seconds(dt(12)) is None


def test_overlapping_and_adjacent_windows_not_double_counted():
    sch = BreakSchedule([win("12:00", "12:30"), win("12:20", "12:50"), win("12:50", "13:00")])
    assert sch.overlap_seconds(dt(11), dt(14)) == 60 * 60
    assert sch.remaining_seconds(dt(12, 25)) == 35 * 60  # merged through 13:00


def test_multi_day_span_counts_each_day():
    sch = BreakSchedule([win("12:00", "12:30")])
    assert sch.overlap_seconds(dt(0), dt(0, day=3)) == 2 * 1800


def test_max_three_windows_and_zero_length_rejected():
    with pytest.raises(ValueError):
        BreakSchedule([win("1:00", "1:10")] * 4)
    with pytest.raises(ValueError):
        BreakWindow(time(10, 0), time(10, 0))
