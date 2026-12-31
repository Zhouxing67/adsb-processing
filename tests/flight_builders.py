"""Lightweight dataclass builders for flight test fixtures."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from adsb_processing.flight import Flight, FlightObservation

DEFAULT_START_UTC = datetime(2024, 6, 1, 0, 0, 0, tzinfo=timezone.utc)


def make_flight(
    flight_id: str,
    points: Sequence[tuple[float, float]],
    *,
    movement: str | None = None,
    start_time: datetime = DEFAULT_START_UTC,
    step_seconds: int = 10,
    timestamps: Sequence[datetime] | None = None,
    observation_metadata: Sequence[dict[str, Any]] | None = None,
    **flight_fields: Any,
) -> Flight:
    """Build a Flight dataclass from (lon, lat) coordinates with monotonic UTC timestamps."""
    if timestamps is not None and len(timestamps) != len(points):
        raise ValueError("timestamps length must match points length")
    if observation_metadata is not None and len(observation_metadata) != len(points):
        raise ValueError("observation_metadata length must match points length")
    observations = tuple(
        FlightObservation(
            flight_id=flight_id,
            timestamp=(
                timestamps[idx]
                if timestamps is not None
                else start_time + timedelta(seconds=idx * step_seconds)
            ),
            longitude=float(lon),
            latitude=float(lat),
            metadata=dict(observation_metadata[idx]) if observation_metadata is not None else {},
        )
        for idx, (lon, lat) in enumerate(points)
    )
    return Flight(
        flight_id=flight_id,
        observations=observations,
        movement=movement,
        **flight_fields,
    )
