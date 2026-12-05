import pandas as pd

from flight import MovementType
from scripts.csv_flights import read_csv_observations


def test_csv_observations_attach_movement_type(tmp_path):
    source = tmp_path / "flights.csv"
    pd.DataFrame(
        {
            "flight_id": ["A", "A"],
            "timestamp": ["2026-01-01 00:00:00", "2026-01-01 00:00:01"],
            "longitude": [116.0, 116.1],
            "latitude": [40.0, 40.1],
        }
    ).to_csv(source, index=False)

    rows = list(read_csv_observations(source, MovementType.ARRIVAL))

    assert [row["movement_type"] for row in rows] == ["arrival", "arrival"]
