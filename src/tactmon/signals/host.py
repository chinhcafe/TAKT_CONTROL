"""SignalHost: the one signal source the station runs, which can be re-wired while the program runs.

Two modes:
  * reconfigurable: built from a SignalsConfig; `apply(cfg)` stops the running source, starts the new one,
    and restores the previous one if the new one cannot start (so a wrong pin never leaves the station deaf);
  * fixed: a source handed in by the caller (tests, the simulator); it cannot be changed.

Hardware check: while `test_start()` is on, events are counted here and NOT passed to the controller, so a
check at the bench never produces a product cycle.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from ..config import SignalsConfig
from ..core.clock import Clock
from ..core.models import TactError
from . import build_signal_source
from .base import SignalCallback, SignalEvent, SignalSource

log = logging.getLogger(__name__)


class SignalStartError(TactError):
    code = "signal_start_failed"


class SignalHost:
    def __init__(self, clock: Clock, sink: SignalCallback, *, cfg: SignalsConfig | None = None,
                 source: SignalSource | None = None) -> None:
        if (cfg is None) == (source is None):
            raise ValueError("give exactly one of cfg (reconfigurable) or source (fixed)")
        self._clock = clock
        self._sink = sink
        self._cfg = cfg
        self._fixed = source is not None
        self._source: SignalSource | None = source
        self._running = False
        self._error: str | None = None
        self._lock = threading.RLock()  # serialises start / stop / apply
        self._state = threading.Lock()  # guards the test counters; never held while starting or stopping a source
        self._testing = False
        self._counts: dict[str, int] = {}
        self._last: dict[str, str] = {}

    # ------------------------------------------------------------ lifecycle --
    @property
    def reconfigurable(self) -> bool:
        return not self._fixed

    @property
    def source(self) -> SignalSource | None:
        return self._source

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            if self._fixed:
                self._source.start(self._on_event)
                self._running = True
                return
            try:
                self._source = build_signal_source(self._cfg, self._clock)
                self._source.start(self._on_event)
                self._running, self._error = True, None
            except Exception as exc:  # the station still starts; the operator fixes the setting on screen
                log.exception("signal source %s did not start", self._cfg.source)
                self._source, self._running, self._error = None, False, str(exc)

    def stop(self) -> None:
        with self._lock:
            self._stop_current()

    def apply(self, cfg: SignalsConfig) -> None:
        """Switch to `cfg` (already validated). Raises SignalStartError and keeps the previous source if it fails."""
        if self._fixed:
            raise SignalStartError("the signal source is fixed in this run")
        with self._lock:
            previous = self._cfg
            self._stop_current()
            self._cfg = cfg
            try:
                self._source = build_signal_source(cfg, self._clock)
                self._source.start(self._on_event)
                self._running, self._error = True, None
            except Exception as exc:
                log.exception("new signal source %s did not start; restoring %s", cfg.source, previous.source)
                self._source, self._running, self._cfg = None, False, previous
                self._restore(previous)
                raise SignalStartError(f"could not start {cfg.source}: {exc}") from exc

    def _restore(self, cfg: SignalsConfig) -> None:
        try:
            self._source = build_signal_source(cfg, self._clock)
            self._source.start(self._on_event)
            self._running, self._error = True, None
        except Exception as exc:
            self._source, self._running, self._error = None, False, str(exc)

    def _stop_current(self) -> None:
        if self._source is not None and self._running:
            self._source.stop()
        self._running = False

    # --------------------------------------------------------------- events --
    def _on_event(self, event: SignalEvent) -> None:
        with self._state:
            if self._testing:
                self._counts[event.channel_id] = self._counts.get(event.channel_id, 0) + 1
                self._last[event.channel_id] = event.at.utc.isoformat(timespec="seconds")
                return
        self._sink(event)

    # ---------------------------------------------------------- hardware check --
    def test_start(self) -> None:
        with self._state:
            self._testing = True
            self._counts = {}
            self._last = {}

    def test_stop(self) -> None:
        with self._state:
            self._testing = False

    def status(self) -> dict[str, Any]:
        source = self._source if self._running else None
        return {
            "type": self._cfg.source if self._cfg is not None else "fixed",
            "running": self._running,
            "error": self._error,
            "levels": source.levels() if source is not None else {},
            "test": self.test_snapshot(),
        }

    def test_snapshot(self) -> dict[str, Any]:
        with self._state:
            return {"active": self._testing, "counts": dict(self._counts), "last": dict(self._last)}
