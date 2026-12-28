"""Project-owned surface observation, event and batch data types."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol

from flight.turnaround.pairing import XY, Event

from .common import _dedupe_reasons, _is_finite_number, _require_utc

type Movement = Literal["arrival", "departure"]
type Confidence = Literal["high", "medium", "low"]


@dataclass(frozen=True, slots=True)
class RunwayTimePoint:
    """Single runway-axis fix directed along actual aircraft travel from the threshold.

    ``along_m`` starts at 0 at the operation threshold (negative on final approach,
    greater than ``runway_length_m`` on departure climb). ``lateral_m`` is signed
    cross-track distance in meters; ``altitude_m`` and ``speed_kt`` are optional.
    """

    timestamp: datetime
    along_m: float
    lateral_m: float
    altitude_m: float | None = None
    speed_kt: float | None = None

    def __post_init__(self) -> None:
        utc_ts = _require_utc(self.timestamp, "timestamp")
        object.__setattr__(self, "timestamp", utc_ts)
        if not _is_finite_number(self.along_m) or not _is_finite_number(self.lateral_m):
            raise ValueError("along_m and lateral_m must be finite")
        if self.altitude_m is not None and not _is_finite_number(self.altitude_m):
            raise ValueError("altitude_m must be finite when provided")
        if self.speed_kt is not None and (
            not _is_finite_number(self.speed_kt) or self.speed_kt < 0.0
        ):
            raise ValueError("speed_kt must be non-negative and finite when provided")


@dataclass(frozen=True, slots=True)
class EventEstimate:
    """Estimated surface event time with explicit interval semantics and reasons."""

    time: datetime | None
    method: str
    source: str
    confidence: Confidence | None
    lower: datetime | None
    upper: datetime | None
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        norm_time = _require_utc(self.time, "time") if self.time is not None else None
        norm_lower = _require_utc(self.lower, "lower") if self.lower is not None else None
        norm_upper = _require_utc(self.upper, "upper") if self.upper is not None else None
        if norm_lower is not None and norm_upper is not None and norm_lower > norm_upper:
            raise ValueError("lower must be <= upper")
        object.__setattr__(self, "time", norm_time)
        object.__setattr__(self, "lower", norm_lower)
        object.__setattr__(self, "upper", norm_upper)
        object.__setattr__(self, "reasons", _dedupe_reasons(self.reasons))


@dataclass(frozen=True, slots=True)
class OccupancyQuantiles:
    p10: float
    p50: float
    p90: float


@dataclass(frozen=True, slots=True)
class BlockPrediction:
    """Total seconds relative to the reported event, not the fitted wheel time."""

    method: str
    duration_s: float
    end_elapsed_s: float | None


@dataclass(frozen=True, slots=True)
class TimingPrediction:
    wheel_shift_s: float | None = None
    occupancy_baseline_s: float | None = None
    occupancy_quantiles: OccupancyQuantiles | None = None
    provider_correction_s: float | None = None
    block: BlockPrediction | None = None
    block_withdrawn: bool = False
    block_prior: datetime | None = None


@dataclass(frozen=True, slots=True)
class SurfaceTimes:
    """Direction-specific surface event estimates and derived taxi/occupancy durations."""

    movement: Movement
    aldt: EventEstimate | None
    runway_exit: EventEstimate | None
    aibt: EventEstimate | None
    aobt: EventEstimate | None
    runway_entry: EventEstimate | None
    atot: EventEstimate | None
    runway_occupancy_s: float | None
    taxi_in_s: float | None
    taxi_out_s: float | None
    surface_taxi_s: float | None
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TimeFlight:
    event: Event
    month: str
    runway: str | None
    runway_conflict: bool
    updated_at: datetime | None = None
    number: str = ""
    aircraft: str = ""
    route: str = ""
    scheduled: datetime | None = None
    stand_revision: dict[str, Any] | None = None
    stand_conflict: bool = False


type Bin = tuple[str, int, int]


@dataclass(frozen=True, slots=True)
class GroundPoint:
    time: datetime
    xy: XY
    kmh: float


@dataclass(frozen=True, slots=True)
class Proxy:
    key: Bin
    time: datetime
    elapsed: float


def missing(reason: str) -> EventEstimate:
    return EventEstimate(None, "missing", "missing", None, None, None, (reason,))


class ProxyPredictor(Protocol):
    def predict(self, p: Proxy) -> EventEstimate | None: ...


@dataclass(frozen=True, slots=True)
class RawFix:
    timestamp: datetime
    longitude: float
    latitude: float
    speed: float | None
    altitude: float | None
    deleted: bool


@dataclass(frozen=True, slots=True)
class TimingRow:
    flight: TimeFlight
    times: SurfaceTimes
    tier: str
    reasons: tuple[str, ...]
    peer: int | None
    fast_deleted: bool
    stand_change: dict[str, Any] | None = None
