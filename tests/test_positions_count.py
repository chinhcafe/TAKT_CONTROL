"""Positions per station: 1 by default, at most 4, and a new channel gets a pin without a failed save."""

from __future__ import annotations

import pytest

from tactmon.config import MAX_POSITIONS, ConfigError, Settings, apply_tunables, signals_from_patch


def positions(n: int) -> list[dict]:
    return [{"id": f"p{i}", "name": f"Vị trí {i}", "debounce_s": 1.0} for i in range(1, n + 1)]


def test_a_new_station_has_one_position():
    assert [p.position_id for p in Settings().positions] == ["p1"]
    assert MAX_POSITIONS == 4


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_one_to_four_positions_are_accepted(n):
    s = Settings()
    apply_tunables(s, {"positions": positions(n), "channel_map": {f"ch{i}": f"p{i}" for i in range(1, n + 1)}})
    assert len(s.positions) == n


@pytest.mark.parametrize("n", [0, 5])
def test_more_or_fewer_than_four_is_refused_and_nothing_changes(n):
    s = Settings()
    before = [p.position_id for p in s.positions]
    with pytest.raises(ConfigError, match="1 to 4 positions"):
        apply_tunables(s, {"positions": positions(n)})
    assert [p.position_id for p in s.positions] == before


def test_a_new_gpio_channel_gets_the_next_free_pin():
    s = Settings()
    s.signals.source = "gpio"
    s.signals.channel_map = {"ch1": "p1"}
    s.signals.gpio = {"channels": {"ch1": 26}}
    apply_tunables(s, {"positions": positions(2), "channel_map": {"ch1": "p1", "ch2": "p2"}})
    assert s.signals.gpio["channels"] == {"ch1": 26, "ch2": 19}


def test_adding_a_position_is_not_blocked_by_a_channel_without_a_key_yet():
    s = Settings()
    s.signals.source = "evdev"
    s.signals.channel_map = {"ch1": "p1"}
    s.signals.evdev = {"device": "/dev/input/by-id/pedal", "keys": {"ch1": "KEY_1"}}
    apply_tunables(s, {"positions": positions(2), "channel_map": {"ch1": "p1", "ch2": "p2"}})
    assert len(s.positions) == 2  # the signals tab asks for the key of ch2 next


def test_the_signal_patch_still_checks_its_own_pins():
    s = Settings()
    s.signals.channel_map = {"ch1": "p1"}
    with pytest.raises(ConfigError, match="BCM number"):
        signals_from_patch(s.signals, {"source": "gpio", "gpio": {"channels": {"ch1": 30}}})
