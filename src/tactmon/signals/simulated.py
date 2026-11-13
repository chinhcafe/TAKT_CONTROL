"""Dev-only source: signals are injected programmatically.

Phase 2 wires it to POST /api/dev/signal (only when settings.dev_mode) and to the
1/2 keys captured by the browser page, so no global keyboard hook is needed.
"""

from __future__ import annotations

from ..core.clock import Clock
from .base import SignalSource


class SimulatedSource(SignalSource):
    def __init__(self, clock: Clock, key_map: dict[str, str] | None = None) -> None:
        super().__init__(clock)
        self.key_map = dict(key_map or {})
        self.running = False

    def _start(self) -> None:
        self.running = True

    def _stop(self) -> None:
        self.running = False

    def trigger(self, channel_id: str) -> None:
        """Pretend the hardware edge on `channel_id` just happened."""
        if not self.running:
            raise RuntimeError("simulated source is not started")
        self._emit(channel_id)

    def press_key(self, key: str) -> None:
        channel = self.key_map.get(key)
        if channel is not None:
            self.trigger(channel)
