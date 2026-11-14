"""Configuration loading. Every key has a default; the YAML file only overrides.

Two layers (see ARCHITECTURE.md):
  1. YAML file  = deployment + hardware wiring + first-boot defaults.
  2. SQLite `settings` table = values managers edit in the UI ("tunables"); they override
     the file. `tunables_to_dict` / `apply_tunables` are the only code that touches them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

import yaml

from .core.alerts import AlertThresholds
from .core.limits import CycleLimits
from .core.models import PositionConfig

POSITION_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,15}$")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class HoldReason:
    code: str
    label: str  # Vietnamese text shown to workers; editable by managers (it is data, not a UI string)
    requires_note: bool = False


DEFAULT_HOLD_REASONS: tuple[HoldReason, ...] = (
    HoldReason("equipment_failure", "Hỏng thiết bị"),
    HoldReason("material_shortage", "Thiếu vật tư / linh kiện"),
    HoldReason("upstream_wait", "Chờ công đoạn trước"),
    HoldReason("quality_check", "Chờ kiểm tra chất lượng"),
    HoldReason("safety", "Sự cố an toàn"),
    HoldReason("other", "Khác (ghi rõ)", requires_note=True),
)


@dataclass
class SoundSettings:
    enabled: bool = True
    volume: float = 0.6  # 0..1


@dataclass
class HubSettings:
    enabled: bool = False  # this station is also the line hub (line settings, pairing, data collection, line reports)
    sync_interval_s: float = 5.0  # a paired station pushes data / pulls config this often


@dataclass
class SignalsConfig:
    source: str = "simulated"  # simulated | gpio | evdev (USB keyboard-type device) | serial (USB-serial lines, framework)
    # channel id -> position id. Change wiring here, never in code.
    channel_map: dict[str, str] = field(default_factory=lambda: {"ch1": "p1"})
    simulated: dict[str, Any] = field(default_factory=lambda: {"keys": {"1": "ch1"}})
    gpio: dict[str, Any] = field(default_factory=dict)
    evdev: dict[str, Any] = field(default_factory=dict)
    serial: dict[str, Any] = field(default_factory=dict)


@dataclass
class Settings:
    station_id: str = "station-01"  # technical id (stable, used by the future central collector)
    line_name: str = "Dây chuyền 1"  # shown on screen and stored with every record (leader edits it)
    station_name: str = "Trạm 1"
    require_worker: bool = True  # a worker must pick their name per position before a shift can start
    timezone: str = "Asia/Ho_Chi_Minh"  # break windows are interpreted in this zone
    db_path: str = "data/tactmon.db"
    exports_dir: str = "data/exports"
    messages_path: str = "config/messages.json"  # end-of-shift encouragement sentences
    dev_mode: bool = False  # enables /api/dev/* (simulated signals, random simulator)
    host: str = "127.0.0.1"
    port: int = 8000
    positions: list[PositionConfig] = field(
        default_factory=lambda: [PositionConfig("p1", "Vị trí 1", 1.0)]
    )
    layout: str = "horizontal"  # horizontal (left/right) | vertical (top/bottom); used by the UI
    alerts: AlertThresholds = field(default_factory=AlertThresholds)
    limits: CycleLimits = field(default_factory=CycleLimits)
    sound: SoundSettings = field(default_factory=SoundSettings)
    hold_reasons: list[HoldReason] = field(default_factory=lambda: list(DEFAULT_HOLD_REASONS))
    chart_points: int = 60
    heartbeat_s: float = 5.0  # checkpoint period; = max accounting lost on power cut
    admin_idle_s: float = 120.0  # manager unlock expires after this much inactivity
    admin_max_attempts: int = 5
    admin_lock_s: float = 30.0
    hub: HubSettings = field(default_factory=HubSettings)
    signals: SignalsConfig = field(default_factory=SignalsConfig)

    def tzinfo(self) -> tzinfo:
        return resolve_timezone(self.timezone)

    def hold_reason(self, code: str) -> HoldReason | None:
        return next((r for r in self.hold_reasons if r.code == code), None)


def resolve_timezone(name: str) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception as exc:  # missing tzdata (Windows) or bad name
        if name in ("Asia/Ho_Chi_Minh", "Asia/Saigon", "Asia/Bangkok"):
            return timezone(timedelta(hours=7), name)  # no DST in these zones
        raise ConfigError(f"unknown timezone {name!r} (install the 'tzdata' package?): {exc}") from exc


def _positions(raw: list[dict[str, Any]]) -> list[PositionConfig]:
    out = []
    for item in raw:
        out.append(
            PositionConfig(
                position_id=str(item["id"]),
                name=str(item.get("name", item["id"])),
                debounce_s=float(item.get("debounce_s", 1.0)),
            )
        )
    return out


def _hold_reasons(raw: list[dict[str, Any]]) -> list[HoldReason]:
    return [HoldReason(str(r["code"]), str(r["label"]), bool(r.get("requires_note", False))) for r in raw]


def validate(s: Settings) -> Settings:
    ids = [p.position_id for p in s.positions]
    if not 1 <= len(ids) <= MAX_POSITIONS:
        raise ConfigError(f"a station has 1 to {MAX_POSITIONS} positions (got {len(ids)})")
    if len(set(ids)) != len(ids):
        raise ConfigError("position ids must be unique")
    for pid in ids:
        if not POSITION_ID_RE.match(pid):
            raise ConfigError(f"invalid position id {pid!r} (use a-z, 0-9, _; max 16 chars)")
    for ch, pos in s.signals.channel_map.items():
        if pos not in ids:
            raise ConfigError(f"channel_map: {ch!r} -> unknown position {pos!r}")
    for p in s.positions:
        if p.debounce_s < 0:
            raise ConfigError(f"position {p.position_id}: debounce_s must be >= 0")
        if not p.name.strip():
            raise ConfigError(f"position {p.position_id}: name must not be empty")
    if s.alerts.red_s > s.alerts.orange_s:
        raise ConfigError("alerts.red_s must be <= alerts.orange_s")
    if s.chart_points < 1 or s.chart_points > 5000 or s.heartbeat_s <= 0:
        raise ConfigError("chart_points must be 1..5000 and heartbeat_s > 0")
    if not s.line_name.strip() or not s.station_name.strip():
        raise ConfigError("line_name and station_name must not be empty")
    if s.layout not in ("horizontal", "vertical"):
        raise ConfigError("layout must be 'horizontal' or 'vertical'")
    if s.hub.sync_interval_s <= 0:
        raise ConfigError("hub.sync_interval_s must be > 0")
    if not 0 <= s.sound.volume <= 1:
        raise ConfigError("sound.volume must be within 0..1")
    codes = [r.code for r in s.hold_reasons]
    if not codes or len(set(codes)) != len(codes) or not all(codes):
        raise ConfigError("hold_reasons needs at least one reason with unique, non-empty codes")
    if any(not r.label.strip() for r in s.hold_reasons):
        raise ConfigError("every hold reason needs a label")
    s.tzinfo()
    return s


def load_settings(path: str | Path | None = None) -> Settings:
    s = Settings()
    if path is not None:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ConfigError("config root must be a mapping")
        for key in ("station_id", "line_name", "station_name", "require_worker", "timezone", "db_path", "exports_dir", "messages_path", "dev_mode",
                    "host", "port", "layout", "chart_points", "heartbeat_s", "admin_idle_s",
                    "admin_max_attempts", "admin_lock_s"):
            if key in data:
                setattr(s, key, data[key])
        if "positions" in data:
            s.positions = _positions(data["positions"])
        if "alerts" in data:
            s.alerts = AlertThresholds(**data["alerts"])
        if "limits" in data:
            try:
                s.limits = CycleLimits(**data["limits"])
            except ValueError as exc:
                raise ConfigError(f"limits: {exc}") from exc
        if "sound" in data:
            s.sound = SoundSettings(**data["sound"])
        if "hold_reasons" in data:
            s.hold_reasons = _hold_reasons(data["hold_reasons"])
        if "hub" in data:
            s.hub = HubSettings(**data["hub"])
        if "signals" in data:
            base = s.signals
            sig = data["signals"]
            s.signals = SignalsConfig(
                source=sig.get("source", base.source),
                channel_map=sig.get("channel_map", base.channel_map),
                simulated=sig.get("simulated", base.simulated),
                gpio=sig.get("gpio", base.gpio),
                evdev=sig.get("evdev", base.evdev),
                serial=sig.get("serial", base.serial),
            )
    return validate(s)


# ----------------------------------------------------------- signal source --
SIGNAL_SOURCES = ("simulated", "gpio", "evdev", "serial")
SIGNAL_PATCH_KEYS = ("source", "gpio", "evdev", "serial")
GPIO_PINS = range(2, 28)  # BCM numbers 2..27 (0 and 1 carry the HAT EEPROM)
SUGGESTED_GPIO_PINS = (26, 19, 13, 6, 5, 22)  # free general-purpose pins, handed out to new channels in this order
MAX_POSITIONS = 4  # positions per station


def signals_to_dict(sig: SignalsConfig) -> dict[str, Any]:
    return {"source": sig.source, "gpio": dict(sig.gpio), "evdev": dict(sig.evdev), "serial": dict(sig.serial)}


def _int(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).strip().lstrip("-").isdigit():
        raise ConfigError(f"{what} must be a whole number")
    return int(value)


def signals_from_patch(base: SignalsConfig, patch: dict[str, Any]) -> SignalsConfig:
    """The signal configuration with `patch` applied (keys: source, gpio, evdev, serial). Raises ConfigError."""
    unknown = set(patch) - set(SIGNAL_PATCH_KEYS)
    if unknown:
        raise ConfigError(f"unknown signals key(s): {', '.join(sorted(unknown))}")
    out = SignalsConfig(source=str(patch.get("source", base.source)), channel_map=dict(base.channel_map),
                        simulated=dict(base.simulated), gpio=dict(base.gpio), evdev=dict(base.evdev), serial=dict(base.serial))
    if "gpio" in patch:
        out.gpio = {**out.gpio, **dict(patch["gpio"])}
        if "channels" in patch["gpio"]:
            out.gpio["channels"] = {str(c): _int(p, f"gpio pin of {c}") for c, p in dict(patch["gpio"]["channels"]).items()}
    if "evdev" in patch:
        out.evdev = {**out.evdev, **dict(patch["evdev"])}
        if "keys" in patch["evdev"]:
            out.evdev["keys"] = {str(c): str(k).strip() for c, k in dict(patch["evdev"]["keys"]).items()}
    if "serial" in patch:
        out.serial = {**out.serial, **dict(patch["serial"])}
        if "codes" in patch["serial"]:
            out.serial["codes"] = {str(c): str(k).strip() for c, k in dict(patch["serial"]["codes"]).items()}
        if "baudrate" in patch["serial"]:
            out.serial["baudrate"] = _int(patch["serial"]["baudrate"], "serial baudrate")
    validate_signals(out)
    return out


def validate_signals(sig: SignalsConfig) -> None:
    """Checks that need no hardware: every mapped channel has a usable pin / key / code for the chosen source."""
    if sig.source not in SIGNAL_SOURCES:
        raise ConfigError(f"signals.source must be one of: {', '.join(SIGNAL_SOURCES)}")
    channels = list(sig.channel_map)
    if sig.source == "gpio":
        pins = sig.gpio.get("channels", {})
        missing = [c for c in channels if c not in pins]
        if missing:
            raise ConfigError(f"gpio: no pin for {', '.join(missing)}")
        for c in channels:
            if pins[c] not in GPIO_PINS:
                raise ConfigError(f"gpio: pin {pins[c]} of {c} is not a BCM number 2..27")
        used = [pins[c] for c in channels]
        if len(set(used)) != len(used):
            raise ConfigError("gpio: two channels share one pin")
    elif sig.source == "evdev":
        if not str(sig.evdev.get("device", "")).strip():
            raise ConfigError("evdev: device path is required (e.g. /dev/input/by-id/...)")
        keys = sig.evdev.get("keys", {})
        missing = [c for c in channels if c not in keys]
        if missing:
            raise ConfigError(f"evdev: no key for {', '.join(missing)}")
    elif sig.source == "serial":
        if not str(sig.serial.get("port", "")).strip():
            raise ConfigError("serial: port is required (e.g. /dev/ttyUSB0)")
        if int(sig.serial.get("baudrate", 9600)) <= 0:
            raise ConfigError("serial: baudrate must be > 0")
        codes = sig.serial.get("codes", {})
        missing = [c for c in channels if c not in codes.values()]
        if missing:
            raise ConfigError(f"serial: no code for {', '.join(missing)}")



def _fill_gpio_pins(sig: SignalsConfig) -> None:
    """A channel added with the positions gets the next free suggested pin, so adding a position never fails."""
    pins = dict(sig.gpio.get("channels", {}))
    used = {int(p) for ch, p in pins.items() if ch in sig.channel_map}
    free = [p for p in SUGGESTED_GPIO_PINS if p not in used]
    for ch in sig.channel_map:
        if ch not in pins and free:
            pins[ch] = free.pop(0)
    sig.gpio = {**sig.gpio, "channels": pins}


# ------------------------------------------------------------------ tunables --
TUNABLE_KEYS = ("line_name", "station_name", "positions", "channel_map", "alerts", "limits", "sound", "hold_reasons", "chart_points", "layout", "signals")


def tunables_to_dict(s: Settings) -> dict[str, Any]:
    return {
        "line_name": s.line_name,
        "station_name": s.station_name,
        "positions": [
            {"id": p.position_id, "name": p.name, "debounce_s": p.debounce_s} for p in s.positions
        ],
        "channel_map": dict(s.signals.channel_map),
        "alerts": {
            "orange_s": s.alerts.orange_s,
            "red_s": s.alerts.red_s,
            "orange_max_frac": s.alerts.orange_max_frac,
            "red_max_frac": s.alerts.red_max_frac,
        },
        "limits": {
            "floor_pct": s.limits.floor_pct,
            "ceiling_pct": s.limits.ceiling_pct,
            "short_policy": s.limits.short_policy,
        },
        "sound": {"enabled": s.sound.enabled, "volume": s.sound.volume},
        "hold_reasons": [
            {"code": r.code, "label": r.label, "requires_note": r.requires_note} for r in s.hold_reasons
        ],
        "chart_points": s.chart_points,
        "layout": s.layout,
        "signals": signals_to_dict(s.signals),
    }


def apply_tunables(s: Settings, patch: dict[str, Any]) -> None:
    """Validate `patch` against a copy of `s`, then commit it. Raises ConfigError, leaves `s` untouched."""
    unknown = set(patch) - set(TUNABLE_KEYS)
    if unknown:
        raise ConfigError(f"unknown setting(s): {', '.join(sorted(unknown))}")
    draft = Settings(**{**s.__dict__})
    draft.signals = SignalsConfig(**{**s.signals.__dict__})
    try:
        if "line_name" in patch:
            draft.line_name = str(patch["line_name"]).strip()
        if "station_name" in patch:
            draft.station_name = str(patch["station_name"]).strip()
        if "positions" in patch:
            draft.positions = _positions(patch["positions"])
        if "channel_map" in patch:
            draft.signals.channel_map = {str(k): str(v) for k, v in patch["channel_map"].items()}
        if "alerts" in patch:
            draft.alerts = AlertThresholds(**{**tunables_to_dict(s)["alerts"], **patch["alerts"]})
        if "limits" in patch:
            draft.limits = CycleLimits(**{**tunables_to_dict(s)["limits"], **patch["limits"]})
        if "sound" in patch:
            draft.sound = SoundSettings(**{**tunables_to_dict(s)["sound"], **patch["sound"]})
        if "hold_reasons" in patch:
            draft.hold_reasons = _hold_reasons(patch["hold_reasons"])
        if "chart_points" in patch:
            draft.chart_points = int(patch["chart_points"])
        if "layout" in patch:
            draft.layout = str(patch["layout"])
        if "signals" in patch:
            draft.signals = signals_from_patch(draft.signals, dict(patch["signals"]))
    except (TypeError, KeyError, ValueError) as exc:
        raise ConfigError(f"invalid setting: {exc}") from exc
    if draft.signals.source == "gpio":
        _fill_gpio_pins(draft.signals)
    validate(draft)
    for key in ("line_name", "station_name", "positions", "alerts", "limits", "sound", "hold_reasons",
                "chart_points", "layout"):
        setattr(s, key, getattr(draft, key))
    s.signals = draft.signals
