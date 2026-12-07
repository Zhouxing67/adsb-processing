from __future__ import annotations

from datetime import datetime, timezone

import pytest

from flight import Flight, FlightObservation


def test_flight_dataclass_properties_and_rows():
    t0 = datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
    t1 = datetime(2026, 1, 1, 0, 0, 2, tzinfo=timezone.utc)
    flight = Flight(
        flight_id="A",
        movement="departure",
        dep_stand_position="009",
        org_runway="01",
        observations=(
            FlightObservation("A", t0, 116.0, 40.0, {"altitude": 20.0}),
            FlightObservation("A", t1, 116.1, 40.1, {"groundspeed": 15.0}),
        ),
    )

    assert flight.point_count == 2
    assert flight.effective_point_count == 2
    assert flight.stand_ref == "009"
    assert flight.runway_ref == "01"
    assert flight.observations[0].altitude == 20.0
    assert flight.observations[1].groundspeed == 15.0
    assert [row["longitude"] for row in flight.rows] == [116.0, 116.1]


def test_flight_requires_at_least_one_observation():
    with pytest.raises(ValueError, match="at least one observation"):
        Flight(flight_id="A", observations=())
