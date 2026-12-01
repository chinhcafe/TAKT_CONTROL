"""The line configuration document: what one xlsx file describes.

A section that is None was not in the file (or had no data rows): it leaves the current settings untouched.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from ..core.models import TactError

ERROR = "error"
WARNING = "warning"


@dataclass(frozen=True)
class Issue:
    """One finding. `code` is stable; the sentence for it lives in text_vi.py / strings.vi.js."""

    code: str
    sheet: str = ""
    row: int = 0  # 1-based Excel row, 0 = the whole sheet / file
    column: str = ""
    detail: str = ""
    level: str = ERROR

    def to_dict(self) -> dict:
        return asdict(self)


class LineFileError(TactError):
    code = "line_file_invalid"

    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("; ".join(f"{i.code} {i.sheet}:{i.row} {i.column} {i.detail}".strip() for i in issues[:5]))
        self.issues = issues


@dataclass
class Worker:
    code: str
    name: str
    station: str = ""  # "" = every station of the line
    position: str = ""  # "" = every position
    row: int = 0


@dataclass
class Position:
    position_id: str
    name: str
    debounce_s: float = 1.0
    gpio_pin: int | None = None
    usb_key: str = ""
    row: int = 0


@dataclass
class Station:
    key: str  # how the file refers to the station; NOT the station_id (that one stays per Pi)
    name: str
    order: int = 1
    source: str = "gpio"  # gpio | evdev | keep (positions only: the wiring on the station stays as it is)
    device: str = ""
    positions: list[Position] = field(default_factory=list)
    row: int = 0


@dataclass
class LineDoc:
    line_id: str = ""
    line_name: str = ""
    mode: str = ""  # flow | independent | ""
    alerts: dict[str, float] = field(default_factory=dict)  # only the values given in the file
    limits: dict[str, Any] = field(default_factory=dict)
    products: list[dict] | None = None  # {code, name, target_tact_s}
    profiles: list[dict] | None = None  # {name, start_time, end_time, breaks: [[a, b]]}  (times 'HH:MM')
    workers: list[Worker] | None = None
    hold_reasons: list[dict] | None = None  # {code, label, requires_note}
    stations: list[Station] | None = None

    def station(self, key: str) -> Station | None:
        return next((s for s in self.stations or [] if s.key.casefold() == key.casefold()), None)

    def to_json(self) -> dict:
        """Plain data, to keep the whole file in the station's database (so the station can be changed on the Pi)."""
        return asdict(self)

    @staticmethod
    def from_json(data: dict) -> "LineDoc":
        data = dict(data)
        workers = data.pop("workers", None)
        stations = data.pop("stations", None)
        doc = LineDoc(**data)
        doc.workers = None if workers is None else [Worker(**w) for w in workers]
        if stations is not None:
            doc.stations = [Station(**{**s, "positions": [Position(**p) for p in s.get("positions", [])]}) for s in stations]
        return doc
