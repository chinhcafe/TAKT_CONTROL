from __future__ import annotations

from ..config import ConfigError, Settings, SignalsConfig
from ..core.clock import Clock
from .base import SignalCallback, SignalEvent, SignalSource
from .simulated import SimulatedSource

__all__ = ["SignalSource", "SignalEvent", "SignalCallback", "SimulatedSource", "build_source", "build_signal_source"]


def build_source(settings: Settings, clock: Clock) -> SignalSource:
    return build_signal_source(settings.signals, clock)


def build_signal_source(cfg: SignalsConfig, clock: Clock) -> SignalSource:
    """Pick the signal source from config. Hardware sources import gpiozero / evdev / pyserial lazily
    (at start), so the app runs on a PC without them."""
    if cfg.source == "simulated":
        return SimulatedSource(clock, cfg.simulated.get("keys", {}))
    if cfg.source == "gpio":
        from .gpio import GpioSource

        channels = {str(k): int(v) for k, v in cfg.gpio.get("channels", {}).items()}
        _check_channels(channels, cfg.channel_map, "gpio")
        return GpioSource(clock, channels, float(cfg.gpio.get("bounce_time", 0.05)))
    if cfg.source == "evdev":
        from .evdev_source import EvdevSource

        keys = {str(k): str(v) for k, v in cfg.evdev.get("keys", {}).items()}
        _check_channels({ch: 0 for ch in keys.values()}, cfg.channel_map, "evdev")
        if "device" not in cfg.evdev:
            raise ValueError("signals.evdev.device is required")
        return EvdevSource(clock, str(cfg.evdev["device"]), keys, bool(cfg.evdev.get("grab", True)),
                           float(cfg.evdev.get("reconnect_s", 2.0)))
    if cfg.source == "serial":
        from .serial_source import SerialSource

        codes = {str(k): str(v) for k, v in cfg.serial.get("codes", {}).items()}
        _check_channels({ch: 0 for ch in codes.values()}, cfg.channel_map, "serial")
        if "port" not in cfg.serial:
            raise ValueError("signals.serial.port is required")
        return SerialSource(clock, str(cfg.serial["port"]), int(cfg.serial.get("baudrate", 9600)), codes,
                            reconnect_s=float(cfg.serial.get("reconnect_s", 2.0)))
    raise ConfigError(f"unknown signal source {cfg.source!r}")


def _check_channels(channels: dict, channel_map: dict, kind: str) -> None:
    unmapped = [c for c in channels if c not in channel_map]
    if unmapped:
        raise ValueError(f"{kind}: channel(s) {unmapped} are not in signals.channel_map (no position would receive them)")
