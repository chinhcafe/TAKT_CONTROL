"""Signal source settings: validation, persistence as tunables, the re-wirable host and the USB-serial framework."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from tactmon.config import ConfigError, Settings, apply_tunables, signals_from_patch, validate_signals
from tactmon.core.clock import FakeClock
from tactmon.signals import SimulatedSource, build_signal_source
from tactmon.signals import host as host_module
from tactmon.signals.base import SignalEvent
from tactmon.signals.host import SignalHost, SignalStartError
from tactmon.signals.serial_source import SerialSource

TZ = timezone(timedelta(hours=7))


def clock() -> FakeClock:
    return FakeClock(datetime(2026, 3, 2, 8, 0, tzinfo=TZ))


def settings(**signals) -> Settings:
    s = Settings()
    s.signals.channel_map = {"ch1": "p1", "ch2": "p2"}
    s.positions = [s.positions[0].__class__("p1", "Vị trí 1"), s.positions[0].__class__("p2", "Vị trí 2")]
    for key, value in signals.items():
        setattr(s.signals, key, value)
    return s


# ---------------------------------------------------------------- validation --
def test_gpio_pins_must_be_bcm_numbers_and_distinct():
    s = settings()
    s.signals.source = "gpio"
    s.signals.gpio = {"channels": {"ch1": 26, "ch2": 19}}
    validate_signals(s.signals)  # good
    s.signals.gpio = {"channels": {"ch1": 26, "ch2": 26}}
    with pytest.raises(ConfigError, match="share one pin"):
        validate_signals(s.signals)
    s.signals.gpio = {"channels": {"ch1": 1, "ch2": 19}}
    with pytest.raises(ConfigError, match="BCM number"):
        validate_signals(s.signals)
    s.signals.gpio = {"channels": {"ch1": 26}}
    with pytest.raises(ConfigError, match="no pin for ch2"):
        validate_signals(s.signals)


def test_evdev_and_serial_need_their_device_and_codes():
    s = settings()
    s.signals.source = "evdev"
    s.signals.evdev = {"device": "", "keys": {"ch1": "KEY_1", "ch2": "KEY_2"}}
    with pytest.raises(ConfigError, match="device path is required"):
        validate_signals(s.signals)
    s.signals.evdev = {"device": "/dev/input/by-id/pedal", "keys": {"ch1": "KEY_1"}}
    with pytest.raises(ConfigError, match="no key for ch2"):
        validate_signals(s.signals)
    s.signals.source = "serial"
    s.signals.serial = {"port": "", "baudrate": 9600, "codes": {"1": "ch1", "2": "ch2"}}
    with pytest.raises(ConfigError, match="port is required"):
        validate_signals(s.signals)
    s.signals.serial = {"port": "/dev/ttyUSB0", "baudrate": 9600, "codes": {"1": "ch1"}}
    with pytest.raises(ConfigError, match="no code for ch2"):
        validate_signals(s.signals)


def test_patch_coerces_numbers_and_rejects_unknown_keys():
    base = settings().signals
    cfg = signals_from_patch(base, {"source": "gpio", "gpio": {"channels": {"ch1": "26", "ch2": "19"}}})
    assert cfg.gpio["channels"] == {"ch1": 26, "ch2": 19}
    with pytest.raises(ConfigError, match="unknown signals key"):
        signals_from_patch(base, {"sourcee": "gpio"})
    with pytest.raises(ConfigError, match="whole number"):
        signals_from_patch(base, {"source": "gpio", "gpio": {"channels": {"ch1": "vingt-six", "ch2": "19"}}})


def test_tunable_is_applied_and_an_invalid_one_changes_nothing():
    s = settings()
    apply_tunables(s, {"signals": {"source": "gpio", "gpio": {"channels": {"ch1": 26, "ch2": 19}}}})
    assert s.signals.source == "gpio" and s.signals.gpio["channels"]["ch1"] == 26
    with pytest.raises(ConfigError):
        apply_tunables(s, {"signals": {"gpio": {"channels": {"ch1": 30, "ch2": 19}}}})
    assert s.signals.gpio["channels"] == {"ch1": 26, "ch2": 19}  # untouched


# ------------------------------------------------------------------ the host --
def test_fixed_host_forwards_events_to_the_sink():
    got: list[SignalEvent] = []
    src = SimulatedSource(clock(), {})
    host = SignalHost(clock(), got.append, source=src)
    host.start()
    src.trigger("ch1")
    host.stop()
    assert [e.channel_id for e in got] == ["ch1"]
    assert host.reconfigurable is False


def test_hardware_check_counts_events_and_does_not_forward_them():
    got: list[SignalEvent] = []
    src = SimulatedSource(clock(), {})
    host = SignalHost(clock(), got.append, source=src)
    host.start()
    host.test_start()
    src.trigger("ch1")
    src.trigger("ch1")
    src.trigger("ch2")
    snap = host.test_snapshot()
    assert snap["active"] is True and snap["counts"] == {"ch1": 2, "ch2": 1}
    assert got == []  # no product cycle while the check runs
    host.test_stop()
    src.trigger("ch2")
    assert [e.channel_id for e in got] == ["ch2"]
    host.stop()


def test_failed_switch_restores_the_previous_source(monkeypatch):
    got: list[SignalEvent] = []
    cfg_sim = settings().signals  # source "simulated" by default
    real_build = host_module.build_signal_source

    def refuse_gpio(cfg, clk):
        if cfg.source == "gpio":
            raise RuntimeError("no GPIO on this machine")
        return real_build(cfg, clk)

    monkeypatch.setattr(host_module, "build_signal_source", refuse_gpio)
    host = SignalHost(clock(), got.append, cfg=cfg_sim)
    host.start()
    assert host.status()["running"] is True and host.status()["type"] == "simulated"

    wanted = signals_from_patch(cfg_sim, {"source": "gpio", "gpio": {"channels": {"ch1": 26, "ch2": 19}}})
    with pytest.raises(SignalStartError, match="could not start gpio"):
        host.apply(wanted)
    status = host.status()
    assert status["running"] is True and status["type"] == "simulated"  # still listening
    host.stop()


def test_station_starts_even_when_the_saved_source_cannot(monkeypatch):
    cfg = signals_from_patch(settings().signals, {"source": "gpio", "gpio": {"channels": {"ch1": 26, "ch2": 19}}})

    def boom(cfg_, clk):
        raise RuntimeError("gpiozero missing")

    monkeypatch.setattr(host_module, "build_signal_source", boom)
    host = SignalHost(clock(), lambda ev: None, cfg=cfg)
    host.start()
    assert host.status()["running"] is False and "gpiozero missing" in host.status()["error"]


# ------------------------------------------------------------ USB serial ----
class FakePort:
    def __init__(self, lines: list[bytes]) -> None:
        self._lines = list(lines)
        self.closed = False

    def readline(self) -> bytes:
        if self._lines:
            return self._lines.pop(0)
        time.sleep(0.01)  # like a read timeout
        return b""

    def close(self) -> None:
        self.closed = True


def test_serial_lines_map_to_channels_and_unknown_lines_are_ignored():
    got: list[SignalEvent] = []
    port = FakePort([b"1\r\n", b"xyz\n", b"2\n", b"1\n"])
    src = SerialSource(clock(), "/dev/ttyUSB0", 9600, {"1": "ch1", "2": "ch2"}, port_factory=lambda p, b: port)
    src.start(got.append)
    deadline = time.time() + 2
    while len(got) < 3 and time.time() < deadline:
        time.sleep(0.01)
    src.stop()
    assert [e.channel_id for e in got] == ["ch1", "ch2", "ch1"]
    assert port.closed is True


def test_serial_keeps_retrying_when_the_adapter_is_missing():
    attempts = []

    def missing(port, baud):
        attempts.append(port)
        raise OSError("no such device")

    src = SerialSource(clock(), "/dev/ttyUSB9", 9600, {"1": "ch1"}, reconnect_s=0.01, port_factory=missing)
    src.start(lambda ev: None)
    time.sleep(0.1)
    src.stop()
    assert len(attempts) >= 2  # retried, did not crash


def test_build_signal_source_creates_the_serial_framework():
    cfg = settings().signals
    cfg.source = "serial"
    cfg.serial = {"port": "/dev/ttyUSB0", "baudrate": 115200, "codes": {"1": "ch1", "2": "ch2"}}
    src = build_signal_source(cfg, clock())
    assert isinstance(src, SerialSource) and src.baudrate == 115200 and src.codes == {"1": "ch1", "2": "ch2"}
