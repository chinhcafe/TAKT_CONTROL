"""Domain value objects and the records the engine emits for persistence."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, time
from enum import Enum

from .breaks import BreakSchedule, BreakWindow
from .clock import Instant


class TactError(Exception):
    """Base class. `code` is a stable machine-readable string (UI maps it to Vietnamese)."""

    code = "error"

    def __init__(self, message: str = "") -> None:
        super().__init__(message or self.code)


class InvalidTransition(TactError):
    code = "invalid_transition"


class NothingToUndo(TactError):
    code = "nothing_to_undo"


class ShiftEnded(TactError):
    code = "shift_ended"


class InvalidProduct(TactError):
    code = "invalid_product"


class HoldActive(TactError):
    code = "hold_active"  # end the hold (with a cause) before stopping / changing product


class HoldReasonRequired(TactError):
    code = "hold_reason_required"


class PositionState(str, Enum):
    IDLE = "idle"  # shift started but no product running (before first start / changeover)
    RUNNING = "running"
    HOLD = "hold"  # run is open but paused: equipment failure / waiting (unplanned stop)


class CycleKind(str, Enum):
    NORMAL = "normal"
    MANUAL = "manual"  # added by a manager (sensor failure); counts +1, carries no tact
    IGNORED = "ignored"  # signal received but not counted
    UNDO = "undo"  # append-only marker cancelling the event in ref_uuid


class IgnoreReason(str, Enum):
    NOT_STARTED = "not_started"
    ON_BREAK = "on_break"
    ON_HOLD = "on_hold"
    DEBOUNCE = "debounce"  # closer than debounce_s to the previous accepted signal
    TOO_SHORT = "too_short"  # shorter than floor_pct of the target tact: treated as noise
    UNMAPPED_CHANNEL = "unmapped_channel"
    AWAITING_RESUME = "awaiting_resume"


HOLD_REASON_SHIFT_END = "shift_end"  # auto-close reason when the shift ends during a hold


class GapKind(str, Enum):
    CHANGEOVER = "changeover"  # Stop -> next Start
    IDLE = "idle"  # shift start -> first Start, or last Stop -> shift end


@dataclass(frozen=True, slots=True)
class ProductSpec:
    code: str
    name: str
    target_tact_s: float

    def __post_init__(self) -> None:
        if not self.target_tact_s > 0:
            raise InvalidProduct(f"target tact must be > 0 (got {self.target_tact_s})")


@dataclass(frozen=True, slots=True)
class PositionConfig:
    position_id: str
    name: str
    debounce_s: float = 1.0


@dataclass(frozen=True, slots=True)
class ShiftProfile:
    name: str
    breaks: tuple[BreakWindow, ...] = ()
    start_time: time | None = None  # used only to suggest a profile at shift start
    end_time: time | None = None
    profile_id: int | None = None

    def schedule(self) -> BreakSchedule:
        return BreakSchedule(self.breaks)


# ---------------------------------------------------------------- records ---
# Emitted by the engine, persisted by the service layer. The engine never does I/O.


@dataclass(frozen=True, slots=True)
class CycleRecord:
    uuid: str
    shift_id: str
    run_id: str | None
    position_id: str
    kind: CycleKind
    at: Instant
    tact_s: float | None = None  # effective seconds since the previous boundary
    target_tact_s: float | None = None  # target at that moment
    reason: str | None = None  # for IGNORED
    ref_uuid: str | None = None  # for UNDO
    flag: str | None = None  # 'short' | 'long' = abnormal cycle (outside the plausibility band)


@dataclass(frozen=True, slots=True)
class RunOpened:
    run_id: str
    shift_id: str
    position_id: str
    run_no: int
    product: ProductSpec
    at: Instant


@dataclass(frozen=True, slots=True)
class RunClosed:
    run_id: str
    position_id: str
    at: Instant
    effective_s: float  # running time excluding breaks and holds
    break_s: float
    abandoned_cycle_s: float  # effective seconds of the unfinished cycle that was dropped
    hold_s: float = 0.0


@dataclass(frozen=True, slots=True)
class HoldOpened:
    hold_id: str
    shift_id: str
    position_id: str
    run_id: str
    at: Instant


@dataclass(frozen=True, slots=True)
class HoldClosed:
    hold_id: str
    position_id: str
    at: Instant
    effective_s: float  # hold duration excluding planned breaks
    reason: str
    note: str = ""


@dataclass(frozen=True, slots=True)
class GapClosed:
    gap_id: str
    shift_id: str
    position_id: str
    kind: GapKind
    started_utc: datetime
    ended_utc: datetime
    effective_s: float


Record = CycleRecord | RunOpened | RunClosed | HoldOpened | HoldClosed | GapClosed


@dataclass(slots=True)
class CycleEntry:
    """In-memory view of a cycle, kept by the engine for statistics and the chart.

    kind is NORMAL / MANUAL for counted cycles, IGNORED for rejected-noise marks
    (tact_s = how long after the previous boundary the noise arrived).
    """

    uuid: str
    run_id: str | None
    kind: CycleKind
    tact_s: float | None
    target_tact_s: float
    at_utc: datetime
    valid: bool = True  # False once undone
    flag: str | None = None


@dataclass(slots=True)
class ActiveRun:
    run_id: str
    run_no: int
    product: ProductSpec
    started_utc: datetime
    run_eff: float = 0.0
    cycle_eff: float = 0.0
    break_s: float = 0.0
    hold_s: float = 0.0


@dataclass(slots=True)
class ActiveHold:
    hold_id: str
    started_utc: datetime
    eff: float = 0.0


@dataclass(frozen=True, slots=True)
class PositionSnapshot:
    position_id: str
    name: str
    state: str
    alert: str
    on_break: bool
    break_remaining_s: float | None
    product_code: str | None
    product_name: str | None
    target_tact_s: float | None
    cycle_elapsed_s: float
    remaining_s: float | None
    remaining_pct: float | None
    late_s: float
    target_qty: int
    actual_qty: int
    qty_diff: int
    worker_cycle_s: float | None  # mean of normal cycles of the current run (abnormal ones removed)
    tact_diff_s: float | None  # worker_cycle_s - target (negative = faster than target)
    avg_tact_s: float | None  # mean of ALL timed cycles of the current run (for reference)
    last_tact_s: float | None
    last_tact_ok: bool | None
    last_flag: str | None
    changeover_s: float
    had_run: bool  # a product already ran on this position this shift (idle now = changeover)
    operating_s: float  # shift-to-date running time (no breaks, no holds)
    downtime_s: float  # shift-to-date hold time (planned breaks removed)
    hold_elapsed_s: float | None  # length of the hold in progress
    floor_s: float | None  # plausibility band for the running product
    ceiling_s: float | None
    abnormal_count: int  # counted cycles flagged abnormal in this shift
    noise_count: int  # signals rejected as noise in this shift
    chart_version: int  # bumps whenever chart data changes

    def to_dict(self) -> dict:
        return asdict(self)
