from datetime import datetime, timedelta, timezone

from tactmon.core.clock import iso_utc, parse_iso


def test_parse_iso_reads_what_iso_utc_writes():
    # iso_utc writes a trailing "Z", which datetime.fromisoformat only accepts from Python 3.11 on
    dt = datetime(2026, 3, 1, 1, 0, 0, 123000, tzinfo=timezone.utc)
    text = iso_utc(dt)
    assert text.endswith("Z")
    assert parse_iso(text) == dt


def test_parse_iso_accepts_offsets_and_returns_utc():
    assert parse_iso("2026-03-01T08:00:00+07:00") == datetime(2026, 3, 1, 1, 0, tzinfo=timezone.utc)
    assert parse_iso("2026-03-01T01:00:00.000z").utcoffset() == timedelta(0)
