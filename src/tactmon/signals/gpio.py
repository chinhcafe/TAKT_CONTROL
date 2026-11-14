"""GpioSource: dry contacts on Raspberry Pi GPIO pins, via gpiozero + lgpio.

Wiring: internal pull-up, the contact connects the pin to GND (active-low), reacting to the
FALLING edge (contact closes). `bounce_time` is gpiozero's hardware-ish debounce; the logical
anti-noise filtering (debounce window and cycle floor) lives in the engine.

*** GPIO pins tolerate 3.3 V ONLY. A 12 V / 24 V factory signal must go through an
    optocoupler or a relay - connecting it directly destroys the Pi. ***

RPi.GPIO is deliberately not used (it does not work on Pi 5 / current Bookworm kernels);
gpiozero's lgpio backend does. gpiozero is imported lazily so the app runs on a PC.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from ..core.clock import Clock
from .base import SignalSource

log = logging.getLogger(__name__)

ButtonFactory = Callable[..., Any]


def _default_button_factory() -> ButtonFactory:
    from gpiozero import Button, Device
    from gpiozero.pins.lgpio import LGPIOFactory

    Device.pin_factory = LGPIOFactory()
    return Button


class GpioSource(SignalSource):
    def __init__(
        self,
        clock: Clock,
        channels: dict[str, int],
        bounce_time: float = 0.05,
        button_factory: ButtonFactory | None = None,
    ) -> None:
        super().__init__(clock)
        if not channels:
            raise ValueError("gpio source needs at least one channel -> BCM pin mapping")
        if len(set(channels.values())) != len(channels):
            raise ValueError("two channels share one GPIO pin")
        self.channels = dict(channels)
        self.bounce_time = float(bounce_time)
        self._factory = button_factory
        self._buttons: list[Any] = []

    def _start(self) -> None:
        factory = self._factory or _default_button_factory()
        for channel, pin in self.channels.items():
            btn = factory(pin, pull_up=True, bounce_time=self.bounce_time)
            btn.when_pressed = lambda ch=channel: self._emit(ch)  # pressed = falling edge on an active-low input
            self._buttons.append(btn)
        log.info("GPIO source started: %s (bounce %.0f ms)", self.channels, self.bounce_time * 1000)

    def levels(self) -> dict[str, bool]:
        return {ch: bool(btn.is_pressed) for ch, btn in zip(self.channels, self._buttons)}

    def _stop(self) -> None:
        for b in self._buttons:
            try:
                b.close()
            except Exception:
                log.exception("closing GPIO button failed")
        self._buttons.clear()
