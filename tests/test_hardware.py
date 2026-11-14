"""Hardware signal sources and the window client, tested with fake devices (no Pi needed)."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from tactmon.config import Settings
from tactmon.core.clock import FakeClock
from tactmon.launcher import PywebviewApplier, WmctrlApplier, sync_once
from tactmon.signals import build_source
from tactmon.signals.evdev_source import EV_KEY, EvdevSource
from tactmon.signals.gpio import GpioSource

from conftest import local


class FakeButton:
    instances: list["FakeButton"] = []

    def __init__(self, pin, pull_up=None, bounce_time=None):
        self.pin, self.pull_up, self.bounce_time = pin, pull_up, bounce_time
        self.when_pressed = None
        self.closed = False
        FakeButton.instances.append(self)

    def close(self):
        self.closed = True


def collect(src):
    got = []
    src.start(got.append)
    return got


def test_gpio_source_is_active_low_with_pullup_and_stamps_events():
    FakeButton.instances.clear()
    clock = FakeClock(local(8, 0))
    src = GpioSource(clock, {"ch1": 17, "ch2": 27}, bounce_time=0.03, button_factory=FakeButton)
    got = collect(src)
    b1, b2 = FakeButton.instances
    assert (b1.pin, b1.pull_up, b1.bounce_time) == (17, True, 0.03) and b2.pin == 27
    clock.advance(1.5)
    b2.when_pressed()  # falling edge on GPIO 27
    clock.advance(0.5)
    b1.when_pressed()
    assert [(e.channel_id, e.at.mono) for e in got] == [("ch2", 1001.5), ("ch1", 1002.0)]
    src.stop()
    assert b1.closed and b2.closed


def test_gpio_source_rejects_bad_wiring():
    with pytest.raises(ValueError):
        GpioSource(FakeClock(local(8)), {})
    with pytest.raises(ValueError):
        GpioSource(FakeClock(local(8)), {"a": 17, "b": 17})


class FakeDevice:
    def __init__(self, events, block=True):
        self.events, self.block = events, block
        self.grabbed = False
        self._closed = threading.Event()

    def grab(self):
        self.grabbed = True

    def read_loop(self):
        yield from self.events
        if self.block:
            self._closed.wait(2)  # real evdev blocks until a key comes or the fd is closed
        raise OSError("device closed")

    def close(self):
        self._closed.set()


class FakeEvdev:
    KEYS = {30: "KEY_A", 48: "KEY_B", 57: "KEY_SPACE"}

    def __init__(self, devices):
        self.devices = list(devices)
        self.opened = []

    def open(self, spec):
        self.opened.append(spec)
        item = self.devices.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def key_names(self, code):
        return [self.KEYS[code]] if code in self.KEYS else []


def ev(code, value, type_=EV_KEY):
    return SimpleNamespace(type=type_, code=code, value=value)


def test_evdev_source_maps_keydown_only_and_grabs_the_device():
    dev = FakeDevice([ev(30, 1), ev(30, 2), ev(30, 0), ev(48, 1), ev(57, 1), ev(30, 1, type_=0)])
    clock = FakeClock(local(8, 0))
    src = EvdevSource(clock, "name:USB Foot Switch", {"KEY_A": "ch1", "KEY_B": "ch2"}, backend=FakeEvdev([dev]))
    got = collect(src)
    deadline = time.time() + 2
    while len(got) < 2 and time.time() < deadline:
        time.sleep(0.01)
    src.stop()
    assert [e.channel_id for e in got] == ["ch1", "ch2"]  # repeat, key-up, unmapped key and non-key events are ignored
    assert dev.grabbed is True


def test_evdev_source_reconnects_after_unplug():
    d2 = FakeDevice([ev(30, 1)])
    backend = FakeEvdev([FileNotFoundError("unplugged"), d2])
    src = EvdevSource(FakeClock(local(8)), "/dev/input/by-id/x", {"KEY_A": "ch1"}, reconnect_s=0.01, backend=backend)  # portable: ok (fake path, never opened)
    got = collect(src)
    deadline = time.time() + 2
    while not got and time.time() < deadline:
        time.sleep(0.01)
    src.stop()
    assert [e.channel_id for e in got] == ["ch1"] and len(backend.opened) >= 2


def test_evdev_without_grab_does_not_grab():
    dev = FakeDevice([])
    src = EvdevSource(FakeClock(local(8)), "x", {"KEY_A": "ch1"}, grab=False, backend=FakeEvdev([dev]))
    src.start(lambda e: None)
    time.sleep(0.1)
    src.stop()
    assert dev.grabbed is False


def test_build_source_from_config_checks_the_channel_map():
    s = Settings()
    s.signals.source = "gpio"
    s.signals.gpio = {"channels": {"ch1": 17}, "bounce_time": 0.02}
    src = build_source(s, FakeClock(local(8)))  # gpiozero is NOT imported until start(): fine on a PC
    assert isinstance(src, GpioSource) and src.bounce_time == 0.02
    s.signals.gpio = {"channels": {"chX": 17}}
    with pytest.raises(ValueError, match="channel_map"):
        build_source(s, FakeClock(local(8)))
    s.signals.source = "evdev"
    s.signals.evdev = {"keys": {"KEY_A": "ch1"}}
    with pytest.raises(ValueError, match="device"):
        build_source(s, FakeClock(local(8)))
    s.signals.evdev = {"device": "name:Foot", "keys": {"KEY_A": "ch1"}}
    assert isinstance(build_source(s, FakeClock(local(8))), EvdevSource)


def test_contact_bounce_through_the_whole_stack_counts_once(tmp_path):
    """A GPIO contact that chatters: only one product is counted, thanks to the engine filters."""
    from tactmon.core.models import ProductSpec, ShiftProfile
    from tactmon.service.controller import StationController
    from tactmon.storage.repository import Repository
    from test_controller import make_settings

    FakeButton.instances.clear()
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path)
    repo = Repository(settings.db_path)
    ctrl = StationController(settings, repo, clock)
    repo.upsert_product(ProductSpec("A", "A", 30), clock.now().utc)
    src = GpioSource(clock, {"ch1": 17}, button_factory=FakeButton)
    src.start(ctrl.handle_signal)
    ctrl.start_shift(ShiftProfile("x"))
    ctrl.start_position("p1", "A")
    press = FakeButton.instances[0].when_pressed
    clock.advance(30)
    press()  # the real completion
    for dt in (0.2, 0.3, 4.0):  # chatter: <1 s (debounce) and 4 s (below the 9 s floor)
        clock.advance(dt)
        press()
    clock.advance(25.5)
    press()  # the next real completion, exactly 30 s after the first
    kinds = [(e["kind"], e["reason"], round(e["tact_s"] or 0, 1)) for e in repo.events_after(0)]
    assert kinds == [("normal", None, 30.0), ("ignored", "debounce", 0.0), ("ignored", "debounce", 0.0),
                     ("ignored", "too_short", 4.5), ("normal", None, 30.0)]
    repo.close()


# ----------------------------------------------------------- window client ---
def test_wmctrl_applier_builds_the_right_commands():
    calls = []
    a = WmctrlApplier(title="T", runner=lambda cmd: calls.append(cmd) or 0)
    a.apply(True)
    a.apply(False)
    assert calls == [["wmctrl", "-r", "T", "-b", "add,above"], ["wmctrl", "-r", "T", "-b", "remove,above"]]
    assert a.on_top is False


def test_sync_once_applies_the_desired_state_only_when_supported():
    posted = []
    reply = {"desired": True}

    def post(path, body):
        posted.append((path, body))
        return reply

    win = SimpleNamespace(on_top=False)
    ok = PywebviewApplier(win, supported=True)
    sync_once(post, ok)
    assert win.on_top is True and posted[0] == ("/api/v1/window/client", {"supported": True, "on_top": False})
    win2 = SimpleNamespace(on_top=False)
    wayland = PywebviewApplier(win2, supported=False)  # Wayland: cannot pin, must say so
    sync_once(post, wayland)
    assert win2.on_top is False and posted[1][1]["supported"] is False


def test_pin_button_flow_over_http(tmp_path):
    from fastapi.testclient import TestClient

    from test_web import make_client

    client, clock, ctrl, repo = make_client(tmp_path)
    with client:
        assert client.get("/api/v1/config").json()["pin_supported"] is False  # plain browser: no window client
        assert client.post("/api/v1/window/pin", json={"on_top": True}).status_code == 501
        assert client.post("/api/v1/window/client", json={"supported": True, "on_top": False}).json()["desired"] is False
        assert client.get("/api/v1/config").json()["pin_supported"] is True
        assert client.post("/api/v1/window/pin", json={"on_top": True}).json() == {"on_top": True}
        assert client.post("/api/v1/window/client", json={"supported": True, "on_top": False}).json()["desired"] is True
        clock.advance(6)  # the window client died: capability expires
        assert client.get("/api/v1/config").json()["pin_supported"] is False
    repo.close()


def test_window_is_resized_when_the_user_toggles_compact_full():
    from tactmon.launcher import window_size

    resized = []

    class Fake:
        supported, on_top = True, False

        def apply(self, on_top):
            pass

        def resize(self, w, h):
            resized.append((w, h))

    replies = iter([{"desired": False, "mode": "compact", "positions": 2},
                    {"desired": False, "mode": "compact", "positions": 2},  # no change -> no resize
                    {"desired": False, "mode": "full", "positions": 2},
                    {"desired": False, "mode": "full", "positions": 2}])
    last: list = []
    for _ in range(4):
        sync_once(lambda path, body: next(replies), Fake(), last)
    assert resized == [window_size("compact", 2), window_size("full", 2)]
    w, h = window_size("compact", 2)
    assert w < 1000 and h < 600  # slim: leaves the screen free for other work
    assert window_size("full", 2) == (1280, 800)


def test_ui_density_choice_is_remembered_for_the_window_client(tmp_path):
    from test_web import make_client

    client, clock, ctrl, repo = make_client(tmp_path)
    with client:
        r = client.post("/api/v1/window/client", json={"supported": True, "on_top": False}).json()
        assert r["mode"] == "compact" and r["positions"] == 1  # compact is the default
        assert client.post("/api/v1/window/mode", json={"mode": "full", "positions": 2}).json() == {"mode": "full"}
        r = client.post("/api/v1/window/client", json={"supported": True, "on_top": False}).json()
        assert (r["mode"], r["positions"]) == ("full", 2)
        assert client.post("/api/v1/window/mode", json={"mode": "tiny"}).status_code == 422
    repo.close()
