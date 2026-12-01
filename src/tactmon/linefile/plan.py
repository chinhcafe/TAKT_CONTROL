"""What applying a line file would change. Pure functions: the preview and the apply use the same result,
and `digest` lets the apply refuse when the data moved after the preview.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from ..config import SUGGESTED_GPIO_PINS
from ..core.alerts import AlertThresholds
from ..core.limits import CycleLimits
from .model import WARNING, Issue, LineDoc, LineFileError, Position, Station, Worker

LINE_WIDE = "*"  # same value as Repository.LINE_WIDE (workers valid on every position)


@dataclass
class Change:
    section: str  # line | products | profiles | workers | hold_reasons | station | positions
    added: list[str] = field(default_factory=list)
    changed: list[list[str]] = field(default_factory=list)  # [item, before, after]
    removed: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.added or self.changed or self.removed)


@dataclass
class Plan:
    changes: list[Change] = field(default_factory=list)
    notices: list[Issue] = field(default_factory=list)
    station: str = ""
    # station targets (None = leave alone)
    tunables: dict = field(default_factory=dict)
    products: list[dict] | None = None
    profiles: list[dict] | None = None
    workers: list[dict] | None = None  # {position_id, code, name}
    # hub targets
    hub_config: dict = field(default_factory=dict)
    hub_line: dict = field(default_factory=dict)  # name / mode
    deferred: bool = False  # the file has several stations and none is chosen for this Pi yet

    @property
    def empty(self) -> bool:
        return not self.changes

    @property
    def digest(self) -> str:
        blob = json.dumps([[c.__dict__ for c in self.changes], self.station, self.tunables, self.products, self.profiles,
                           self.workers, self.hub_config, self.hub_line, self.deferred], sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:16]

    def to_dict(self) -> dict:
        return {"station": self.station, "changes": [c.__dict__ for c in self.changes], "deferred": self.deferred,
                "notices": [n.to_dict() for n in self.notices], "digest": self.digest, "empty": self.empty}

    def add(self, change: Change) -> bool:
        if change:
            self.changes.append(change)
        return bool(change)

    def note(self, code: str, detail: str = "") -> None:
        self.notices.append(Issue(code, detail=detail, level=WARNING))


def _diff(section: str, before: dict[str, str], after: dict[str, str]) -> Change:
    return Change(section,
                  added=[f"{k} · {v}" if v else k for k, v in after.items() if k not in before],
                  changed=[[k, before[k], v] for k, v in after.items() if k in before and before[k] != v],
                  removed=[f"{k} · {v}" if v else k for k, v in before.items() if k not in after])


def _num(x) -> str:
    return f"{float(x):g}"


def _products(items) -> dict[str, str]:
    return {p["code"]: f"{p['name']} · {_num(p['target_tact_s'])} s" for p in items}


def _profiles(items) -> dict[str, str]:
    def text(p):
        hours = f"{p.get('start_time') or '--:--'}-{p.get('end_time') or '--:--'}"
        return " · ".join([hours, *(f"{a}-{b}" for a, b in p.get("breaks", []))])

    return {p["name"]: text(p) for p in items}


def _workers(items) -> dict[str, str]:
    # a worker valid on every position is listed by code alone
    return {w["code"] if w["position_id"] == LINE_WIDE else f"{w['code']} ({w['position_id']})": w["name"] for w in items}


def _holds(items) -> dict[str, str]:
    return {h["code"]: h["label"] + (" · (*)" if h["requires_note"] else "") for h in items}


def _settings_values(prefix: str, values: dict) -> dict[str, str]:
    return {f"{prefix}.{k}": v if isinstance(v, str) else _num(v) for k, v in values.items()}


def choose_station(doc: LineDoc, key: str | None, assigned: str | None = None) -> tuple[Station | None, bool]:
    """(station, deferred). No key and several stations: this Pi keeps the station it already has in the file,
    otherwise the choice is left for later (made on the Pi's own screen)."""
    if not doc.stations:
        return None, False
    if not key:
        if len(doc.stations) == 1:
            return doc.stations[0], False
        kept = doc.station(assigned) if assigned else None
        return (kept, False) if kept is not None else (None, True)
    station = doc.station(key)
    if station is None:
        raise LineFileError([Issue("unknown_station", detail=key)])
    return station, False


def _wiring(position_id: str, channel_map: dict, signals: dict) -> str:
    channel = next((c for c, p in channel_map.items() if p == position_id), None)
    if signals["source"] == "gpio":
        return f"GPIO {signals['gpio'].get('channels', {}).get(channel, '?')}"
    if signals["source"] == "evdev":
        return f"USB {signals['evdev'].get('keys', {}).get(channel, '?')}"
    return "—"  # simulated / serial: no per-position wiring to show


def _kept_channels(station: Station, channel_map: dict) -> dict[str, Position]:
    """A position keeps its channel; a new one gets the next free chN."""
    ids = {p.position_id: p for p in station.positions}
    channels = {c: ids[pid] for c, pid in channel_map.items() if pid in ids}
    n = 1
    for p in station.positions:
        if p not in channels.values():
            while f"ch{n}" in channels:
                n += 1
            channels[f"ch{n}"] = p
    return channels


def _station_tunables(plan: Plan, station: Station, tunables: dict) -> None:
    signals = tunables["signals"]
    keep = station.source == "keep"
    channels = (_kept_channels(station, tunables["channel_map"]) if keep
                else {f"ch{i}": p for i, p in enumerate(station.positions, start=1)})
    channel_map = {c: p.position_id for c, p in channels.items()}
    before = {"name": tunables["station_name"], "source": signals["source"]}
    after = {"name": station.name, "source": signals["source"] if keep else station.source}
    if station.source == "evdev":
        before["device"] = str(signals["evdev"].get("device", "")) if signals["source"] == "evdev" else ""
        after["device"] = station.device
    if plan.add(_diff("station", before, after)) and station.name != tunables["station_name"]:
        plan.tunables["station_name"] = station.name

    old = {p["id"]: f"{p['name']} · {_num(p['debounce_s'])} s · {_wiring(p['id'], tunables['channel_map'], signals)}"
           for p in tunables["positions"]}
    new = {}
    for p in station.positions:
        if keep:
            wire = _wiring(p.position_id, channel_map, signals)
        else:
            wire = f"GPIO {p.gpio_pin}" if station.source == "gpio" else f"USB {p.usb_key}"
        new[p.position_id] = f"{p.name} · {_num(p.debounce_s)} s · {wire}"
    changed = plan.add(_diff("positions", old, new))
    device_changed = station.source == "evdev" and before.get("device") != station.device
    if changed or device_changed or after["source"] != signals["source"]:
        plan.tunables["positions"] = [{"id": p.position_id, "name": p.name, "debounce_s": p.debounce_s}
                                      for p in station.positions]
        plan.tunables["channel_map"] = channel_map
        if keep:
            return
        if station.source == "gpio":
            patch = {"source": "gpio", "gpio": {"channels": {c: p.gpio_pin for c, p in channels.items()}}}
        else:
            patch = {"source": "evdev", "evdev": {"device": station.device,
                                                  "keys": {c: p.usb_key for c, p in channels.items()}}}
        plan.tunables["signals"] = patch


def _line_values(plan: Plan, doc: LineDoc, name: str, alerts: dict | None, limits: dict | None) -> dict:
    """Line name / alerts / limits that differ from the current ones (file values merged over current)."""
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    out: dict = {}
    if doc.line_name and doc.line_name != name:
        before["name"], after["name"] = name, doc.line_name
        out["line_name"] = doc.line_name
    for key, given, current, cls in (("alerts", doc.alerts, alerts, AlertThresholds),
                                     ("limits", doc.limits, limits, CycleLimits)):
        if not given:
            continue
        base = current or {f: getattr(cls(), f) for f in cls.__dataclass_fields__}
        merged = {**base, **given}
        old, new = _settings_values(key, base), _settings_values(key, merged)
        if current is None or old != new:
            out[key] = merged
            before.update({k: v for k, v in old.items() if v != new[k]} if current is not None else {})
            after.update({k: v for k, v in new.items() if current is None or v != old[k]})
    plan.add(_diff("line", before, after))
    return out


def plan_station(doc: LineDoc, station_key: str | None, state: dict, scope: str = "all") -> Plan:
    """`state`: tunables, products, profiles (local), workers (local: position_id, code, name),
    line_workers (keys pushed by the hub), paired, station_key (the one this Pi already has).

    scope "station" is a change of station on the Pi: only what belongs to the station (name, positions, signals, roster).
    The shared parts are not applied again, so what was edited on the screen since the import is not undone."""
    station, deferred = choose_station(doc, station_key, state.get("station_key"))
    paired = state["paired"]
    plan = Plan(station=station.key if station else "", deferred=deferred)
    tunables = state["tunables"]
    if deferred:
        plan.note("station_deferred", ", ".join(s.key for s in doc.stations))

    if scope == "station":
        pass
    elif paired:
        for section, present in (("line", doc.line_name or doc.alerts or doc.limits), ("products", doc.products is not None),
                                 ("profiles", doc.profiles is not None), ("hold_reasons", doc.hold_reasons is not None)):
            if present:
                plan.note("skipped_line_managed", section)
    else:
        plan.tunables.update(_line_values(plan, doc, tunables["line_name"], tunables["alerts"], tunables["limits"]))
        if doc.products is not None and plan.add(_diff("products", _products(state["products"]), _products(doc.products))):
            plan.products = doc.products
        if doc.profiles is not None and plan.add(_diff("profiles", _profiles(state["profiles"]), _profiles(doc.profiles))):
            plan.profiles = doc.profiles
        if doc.hold_reasons is not None and plan.add(
                _diff("hold_reasons", _holds(tunables["hold_reasons"]), _holds(doc.hold_reasons))):
            plan.tunables["hold_reasons"] = doc.hold_reasons

    if station is not None:
        _station_tunables(plan, station, tunables)

    if doc.workers is not None:
        positions = {p.position_id for p in station.positions} if station else {p["id"] for p in tunables["positions"]}
        wanted: dict[tuple[str, str], dict] = {}
        other, no_station = 0, 0
        for w in doc.workers:
            if w.station:
                if station is None:
                    no_station += 1
                    continue
                if w.station.casefold() != station.key.casefold():
                    other += 1
                    continue
            elif paired:
                continue  # line-wide rows come from the hub
            if w.position and w.position not in positions:
                other += 1
                continue
            pid = w.position or LINE_WIDE
            if paired and (pid, w.code) in state["line_workers"]:
                continue  # the hub already provides exactly this entry
            wanted[(pid, w.code)] = {"position_id": pid, "code": w.code, "name": w.name}
        if other and scope != "station":
            plan.note("skipped_other_station", str(other))
        if no_station and not deferred:
            plan.note("skipped_no_station", str(no_station))
        if paired and scope != "station":
            plan.note("skipped_line_managed", "workers")
        # importing: nothing in the file is meant for this station -> leave its roster alone rather than empty it.
        # Changing station: the roster IS the new station's, even when it is empty (the preview shows who goes).
        if (wanted or scope == "station") and plan.add(
                _diff("workers", _workers(state["workers"]), _workers(wanted.values()))):
            plan.workers = list(wanted.values())
    return plan


def plan_hub(doc: LineDoc, line: dict | None) -> Plan:
    """`line` is HubStore.get_line() output, or None when the line will be created."""
    plan = Plan()
    config = (line or {}).get("config") or {"products": [], "profiles": [], "workers": [], "hold_reasons": None,
                                            "alerts": None, "limits": None}
    name = line["name"] if line else ""
    values = _line_values(plan, doc, name, config["alerts"], config["limits"])
    if "line_name" in values:
        plan.hub_line["name"] = values.pop("line_name")
    plan.hub_config.update(values)
    if doc.mode and (line is None or doc.mode != line["mode"]):
        plan.add(_diff("line", {"mode": line["mode"]} if line else {}, {"mode": doc.mode}))
        plan.hub_line["mode"] = doc.mode
    if doc.products is not None and plan.add(_diff("products", _products(config["products"]), _products(doc.products))):
        plan.hub_config["products"] = doc.products
    if doc.profiles is not None and plan.add(_diff("profiles", _profiles(config["profiles"]), _profiles(doc.profiles))):
        plan.hub_config["profiles"] = doc.profiles
    if doc.hold_reasons is not None and plan.add(
            _diff("hold_reasons", _holds(config["hold_reasons"] or []), _holds(doc.hold_reasons))):
        plan.hub_config["hold_reasons"] = doc.hold_reasons
    if doc.workers is not None:
        shared = [{"code": w.code, "name": w.name} for w in doc.workers if not w.station and not w.position]
        restricted = len(doc.workers) - len(shared)
        if restricted:
            plan.note("hub_station_part", f"workers: {restricted}")
        if shared and plan.add(_diff("workers", {w["code"]: w["name"] for w in config["workers"]},
                                     {w["code"]: w["name"] for w in shared})):
            plan.hub_config["workers"] = shared
    if doc.stations:
        plan.note("hub_station_part", "stations: " + ", ".join(s.key for s in doc.stations))
    current = (line or {}).get("current_product")
    if current and "products" in plan.hub_config and current not in {p["code"] for p in doc.products}:
        raise LineFileError([Issue("current_product_removed", detail=current)])
    return plan


def station_doc(state: dict, key: str, order: int) -> LineDoc:
    """The current settings of one station as a document (export)."""
    t = state["tunables"]
    signals = t["signals"]
    source = signals["source"] if signals["source"] in ("gpio", "evdev") else "keep"  # simulated / serial
    pins = signals["gpio"].get("channels", {})
    keys = signals["evdev"].get("keys", {})
    positions = []
    for i, p in enumerate(t["positions"]):
        channel = next((c for c, pid in t["channel_map"].items() if pid == p["id"]), f"ch{i + 1}")
        positions.append(Position(p["id"], p["name"], p["debounce_s"],
                                  int(pins.get(channel, SUGGESTED_GPIO_PINS[i])) if source == "gpio" else None,
                                  str(keys.get(channel, "")) if source == "evdev" else ""))
    device = str(signals["evdev"].get("device", "")) if source == "evdev" else ""
    workers = []
    for w in state["all_workers"]:
        every_station = w["position_id"] == LINE_WIDE and (w["source"] == "line" or not state["paired"])
        workers.append(Worker(w["code"], w["name"], "" if every_station else key,
                              "" if w["position_id"] == LINE_WIDE else w["position_id"]))
    return LineDoc(
        line_id=state.get("line_id", ""), line_name=t["line_name"], mode=state.get("mode", ""),
        alerts=dict(t["alerts"]), limits=dict(t["limits"]),
        products=state["all_products"], profiles=state["all_profiles"], workers=workers,
        hold_reasons=t["hold_reasons"],
        stations=[Station(key, t["station_name"], order, source, device, positions)],
    )


def hub_doc(line: dict) -> LineDoc:
    config = line["config"]
    return LineDoc(
        line_id=line["id"], line_name=line["name"], mode=line["mode"],
        alerts=dict(config["alerts"] or {}), limits=dict(config["limits"] or {}),
        products=config["products"], profiles=config["profiles"],
        workers=[Worker(w["code"], w["name"]) for w in config["workers"]],
        hold_reasons=config["hold_reasons"] or [],
    )
