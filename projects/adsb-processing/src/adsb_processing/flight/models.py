"""Validated ADS-B trajectories and summary models."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

from adsb_processing.utils.json_value import to_json_value


class MovementType(str, Enum):
    """Operational context attached to loaded ADS-B observations."""

    ARRIVAL = "arrival"
    DEPARTURE = "departure"


@dataclass(frozen=True, slots=True)
class MatchPoint:
    """One logical-order spatial point for map matching without timestamps."""

    longitude: float
    latitude: float
    track: float | None = None


@dataclass(frozen=True, slots=True)
class MatchTrack:
    """Non-empty logical-order trajectory and OD metadata for map matching."""

    flight_id: str
    points: tuple[MatchPoint, ...]
    movement: str | None = None
    stand: str | None = None
    runway: str | None = None
    od_error: str | None = None

    def __post_init__(self) -> None:
        if not self.points:
            raise ValueError("MatchTrack must contain at least one point")

    @property
    def stand_ref(self) -> str | None:
        return self.stand

    @property
    def runway_ref(self) -> str | None:
        return self.runway

    @property
    def point_count(self) -> int:
        return len(self.points)


@dataclass(frozen=True, slots=True)
class FlightHeader:
    """Flight identity and raw reported metadata decoupled from ORM and observations."""

    flight_pk: int
    movement: str
    flight_id: str
    number: str | None
    a_num: str | None
    r_type: str | None
    org_name: str | None
    dst_name: str | None
    stand: str | None
    runway: str | None
    sche_dep: datetime | None
    sche_arr: datetime | None
    actual_dep: datetime | None
    actual_arr: datetime | None
    source_month: str | None
    updated_at: datetime
    conflict_fields: Mapping[str, object]
    od_review: Mapping[str, object] | None


@dataclass(frozen=True, slots=True)
class TimedFix:
    """One real-time-ordered ADS-B fix with explicit physical units."""

    timestamp: datetime
    longitude: float
    latitude: float
    speed_kt: float | None
    altitude_m: float | None
    deleted: bool


@dataclass(slots=True)
class FlightObservation:
    """A trajectory point with its original observation attributes."""

    flight_id: str
    timestamp: datetime
    longitude: float
    latitude: float
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def altitude(self) -> float | None:
        value = to_json_value(self.metadata.get("altitude"))
        return float(value) if isinstance(value, (int, float)) else None

    @property
    def groundspeed(self) -> float | None:
        value = to_json_value(self.metadata.get("groundspeed"))
        return float(value) if isinstance(value, (int, float)) else None

    def to_record(self) -> dict[str, Any]:
        return {
            "flight_id": self.flight_id,
            "timestamp": self.timestamp,
            "longitude": self.longitude,
            "latitude": self.latitude,
            **self.metadata,
        }


@dataclass(slots=True)
class Flight:
    """One validated trajectory with UTC observations (order depends on loader)."""

    flight_id: str
    observations: tuple[FlightObservation, ...]
    movement: str | None = None

    number: str | None = None
    org_name: str | None = None
    dst_name: str | None = None
    r_type: str | None = None
    a_num: str | None = None

    stand: str | None = None
    runway: str | None = None

    sche_dep: datetime | None = None
    sche_arr: datetime | None = None
    actual_dep: datetime | None = None
    actual_arr: datetime | None = None

    od_error: str | None = None

    def __post_init__(self) -> None:
        if not self.observations:
            raise ValueError("Flight must contain at least one observation")

    @property
    def stand_ref(self) -> str | None:
        return self.stand

    @property
    def runway_ref(self) -> str | None:
        return self.runway

    @property
    def point_count(self) -> int:
        return len(self.observations)

    @property
    def effective_point_count(self) -> int:
        return len({(obs.longitude, obs.latitude) for obs in self.observations})


type MatchInput = MatchTrack | Flight


@dataclass(frozen=True, slots=True)
class FlightSummary:
    movement: str
    flight_id: str
    flight_number: str | None
    start_time: datetime
    end_time: datetime
    point_count: int
    stand_position: str | None
    runway: str | None = None
    effective_point_count: int = 0
