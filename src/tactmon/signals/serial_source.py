"""SerialSource: completion signals sent as text lines over a USB-serial adapter.

Framework for a future USB-serial station: each line received (stripped, ASCII) is looked up in `codes`
(code -> channel); a match emits one event on that channel, anything else is ignored. The port is opened by
`port_factory` (pyserial by default, imported lazily) so the framing can be tested on a PC with a fake port.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from ..core.clock import Clock
from .base import SignalSource

log = logging.getLogger(__name__)

PortFactory = Callable[[str, int], Any]


def _default_port_factory(port: str, baudrate: int) -> Any:
    import serial  # pyserial, present only on stations that use a serial adapter

    return serial.Serial(port, baudrate, timeout=0.2)


class SerialSource(SignalSource):
    def __init__(
        self,
        clock: Clock,
        port: str,
        baudrate: int,
        codes: dict[str, str],
        *,
        reconnect_s: float = 2.0,
        port_factory: PortFactory | None = None,
    ) -> None:
        super().__init__(clock)
        if not codes:
            raise ValueError("serial source needs at least one code -> channel mapping")
        self.port = str(port)
        self.baudrate = int(baudrate)
        self.codes = {str(code): str(channel) for code, channel in codes.items()}
        self.reconnect_s = float(reconnect_s)
        self._factory = port_factory or _default_port_factory
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None
        self._handle: Any = None

    def _start(self) -> None:
        self._halt.clear()
        self._thread = threading.Thread(target=self._run, name="serial-signal", daemon=True)
        self._thread.start()
        log.info("serial source started on %s @ %d baud: %s", self.port, self.baudrate, self.codes)

    def _stop(self) -> None:
        self._halt.set()
        self._close()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def _run(self) -> None:
        while not self._halt.is_set():
            try:
                if self._handle is None:
                    self._handle = self._factory(self.port, self.baudrate)
                raw = self._handle.readline()
            except Exception as exc:  # unplugged adapter, permission error: keep trying, never crash the station
                log.warning("serial port %s: %s (retry in %.1f s)", self.port, exc, self.reconnect_s)
                self._close()
                self._halt.wait(self.reconnect_s)
                continue
            if not raw:  # read timed out: nothing received
                continue
            channel = self.codes.get(raw.decode("ascii", "replace").strip())
            if channel is not None:
                self._emit(channel)

    def _close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            try:
                handle.close()
            except Exception:
                log.exception("closing serial port failed")
