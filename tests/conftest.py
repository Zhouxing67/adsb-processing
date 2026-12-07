import pytest
from flight_database_fixture import create_flight_database


@pytest.fixture
def flight_samples():
    from datetime import datetime, timezone

    from flight_builders import make_flight

    return [
        make_flight(
            "sample",
            [(0.0, 0.0), (0.001, 0.001)],
            start_time=datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
            step_seconds=60,
        )
    ]


@pytest.fixture
def flight_database_factory():
    opened = []

    def create(flights, movement_types=None):
        database = create_flight_database(flights, movement_types)
        opened.append(database)
        return database

    yield create
    for database in opened:
        database.close()
