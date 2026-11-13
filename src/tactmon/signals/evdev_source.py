"""EvdevSource: a USB button / foot switch that pretends to be a keyboard.

* The device is selected by path (/dev/input/by-id/...) or by name ("name:USB Foot Switch"),
  so it keeps working when /dev/input/eventN renumbers after a reboot.
* The device is GRABBED (exclusive), so its key presses never reach other applications
  (no stray letters typed into the browser, no accidental shortcuts).
* Key-down events map to channels through `keys` (e.g. {"KEY_A": "ch1"}). Auto-repeat and
  key-up are ignored. If the device is unplugged, the source retries every `reconnect_s`.
* The python `evdev` package is imported lazily so the app runs on a PC.
* Needs read access to /dev/input/*: add the service user to the `input` group.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Iterable

from ..core.clock import Clock
from .base import SignalSource

log = logging.getLogger(__name__)

EV_KEY = 1
KEY_DOWN = 1


class _RealEvdev:
    """Thin adapter so tests can substitute a fake."""

    def open(self, spec: str) -> Any:
        import evdev

        if spec.startswith("name:"):
            wanted = spec[5:].strip().lower()
            for path in evdev.list_devices():
                dev = evdev.InputDevice(path)
                if wanted in dev.name.lower():
                    return dev
                dev.close()
            raise FileNotFoundError(f"no input device named like {wanted!r}")
        return evdev.InputDevice(spec)

    def key_names(self, code: int) -> Iterable[str]:
        from evdev import ecodes

        name = ecodes.KEY.get(code) or ecodes.BTN.get(code)
        return [name] if isinstance(name, str) else list(name or [])


class EvdevSource(SignalSource):
    def __init__(
        self,
        clock: Clock,
        device: str,
        keys: dict[str, str],
        grab: bool = True,
        reconnect_s: float = 2.0,
        backend: Any = None,
    ) -> None:
        super().__init__(clock)
        if not keys:
            raise ValueError("evdev source needs a key -> channel mapping")
        self.device_spec = device
        self.keys = dict(keys)
        self.grab = grab
        self.reconnect_s = reconnect_s
        self._backend = backend or _RealEvdev()
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._dev: Any = None

    def _start(self) -> None:
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._run, name="evdev-source", daemon=True)
        self._thread.start()

    def _stop(self) -> None:
        self._stop_evt.set()
        dev = self._dev
        if dev is not None:
            try:
                dev.close()  # unblocks read_loop
            except Exception:
                pass
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self) -> None:
        while not self._stop_evt.is_set():
            try:
                dev = self._backend.open(self.device_spec)
                self._dev = dev
                if self.grab:
                    dev.grab()
                log.info("evdev source attached to %s", self.device_spec)
                for ev in dev.read_loop():
                    if self._stop_evt.is_set():
                        break
                    self.handle_event(ev)
            except Exception as exc:  # unplugged, permission problem, ...
                if self._stop_evt.is_set():
                    break
                log.warning("evdev device %s unavailable (%s); retrying in %.0f s", self.device_spec, exc, self.reconnect_s)
            finally:
                self._dev = None
            self._stop_evt.wait(self.reconnect_s)

    def handle_event(self, ev: Any) -> None:
        if ev.type != EV_KEY or ev.value != KEY_DOWN:
            return
        for name in self._backend.key_names(ev.code):
            channel = self.keys.get(name)
            if channel is not None:
                self._emit(channel)
                return
