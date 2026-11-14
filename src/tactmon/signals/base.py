"""SignalSource abstraction: hardware -> (channel_id, timestamp) events.

A source stamps the event with the clock at the moment the edge is seen, so later
processing delay does not distort tact. Sources run callbacks on their own thread;
the receiver (StationController.handle_signal) is thread-safe.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from ..core.clock import Clock, Instant


@dataclass(frozen=True, slots=True)
class SignalEvent:
    channel_id: str
    at: Instant


SignalCallback = Callable[[SignalEvent], None]


class SignalSource(ABC):
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._callback: SignalCallback | None = None

    def start(self, callback: SignalCallback) -> None:
        self._callback = callback
        self._start()

    def stop(self) -> None:
        self._stop()
        self._callback = None

    def _emit(self, channel_id: str) -> None:
        cb = self._callback
        if cb is not None:
            cb(SignalEvent(channel_id, self._clock.now()))

    def levels(self) -> dict[str, bool]:
        """Channel -> pressed right now, for the hardware check. Sources that cannot tell return {}."""
        return {}

    @abstractmethod
    def _start(self) -> None: ...

    @abstractmethod
    def _stop(self) -> None: ...
