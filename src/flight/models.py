"""Validated ADS-B trajectories and summary models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

from utils.json_value import to_json_value


class MovementType(str, Enum):
    """Operational context attached to loaded ADS-B observations."""

    ARRIVAL = "arrival"
    DEPARTURE = "departure"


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
    """One validated trajectory with UTC observations in stable time order."""

    flight_id: str
    observations: tuple[FlightObservation, ...]
    movement: str | None = None

    number: str | None = None
    org_name: str | None = None
    dst_name: str | None = None
    r_type: str | None = None
    a_num: str | None = None

    org_runway: str | None = None
    dst_runway: str | None = None
    dep_stand_position: str | None = None
    arr_stand_position: str | None = None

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
        if self.movement == "departure":
            return self.dep_stand_position
        return self.arr_stand_position if self.movement == "arrival" else None

    @property
    def runway_ref(self) -> str | None:
        if self.movement == "departure":
            return self.org_runway
        return self.dst_runway if self.movement == "arrival" else None

    @property
    def rows(self) -> tuple[dict[str, Any], ...]:
        """Return record snapshots for callers that consume raw fields."""
        flight_fields = {
            name: value
            for name in (
                "number",
                "org_name",
                "dst_name",
                "r_type",
                "a_num",
                "org_runway",
                "dst_runway",
                "dep_stand_position",
                "arr_stand_position",
                "sche_dep",
                "sche_arr",
                "actual_dep",
                "actual_arr",
            )
            if (value := getattr(self, name)) is not None
        }
        return tuple({**flight_fields, **point.to_record()} for point in self.observations)

    @property
    def point_count(self) -> int:
        return len(self.observations)

    @property
    def effective_point_count(self) -> int:
        return len({(obs.longitude, obs.latitude) for obs in self.observations})


@dataclass(frozen=True, slots=True)
class FlightSummary:
    movement: str
    flight_id: str
    flight_number: str | None
    number_count: int
    start_time: datetime
    end_time: datetime
    point_count: int
    stand_position: str | None
    stand_count: int = 1
    runway: str | None = None
    effective_point_count: int = 0
