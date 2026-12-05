"""Build flight trajectories from sample CSV files used in tests."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from flight import Flight, MovementType
from scripts.csv_flights import read_csv_observations


def load_csv_flights(
    file: str | Path,
    movement_type: MovementType = MovementType.UNKNOWN,
    input_timezone: str = "UTC",
) -> Iterator[Flight]:
    """Yield validated trajectories in flight ID order."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in read_csv_observations(file, movement_type, input_timezone):
        grouped.setdefault(row["flight_id"], []).append(row)
    for identifier in sorted(grouped):
        yield Flight(grouped[identifier])
