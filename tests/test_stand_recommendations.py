from datetime import datetime, timedelta, timezone

import networkx as nx
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight import Flight, FlightObservation
from airport_workbench.flights.stand_recommendations import StandGeometryIndex


@pytest.mark.parametrize("movement", ["arrival", "departure"])
def test_stand_geometry_uses_event_side_and_distinct_neighbour(movement):
    transform = Transformer.from_crs(32650, 4326, always_xy=True)
    graph = nx.MultiGraph()
    for i, (ref, y) in enumerate([("A", 0), ("A", 1), ("B", 24)]):
        coords = [transform.transform(450000 + x, 4428000 + y) for x in (0, 40)]
        u, v = str(2 * i + 1), str(2 * i + 2)
        graph.add_node(u, pos=coords[0])
        graph.add_node(v, pos=coords[1])
        graph.add_edge(u, v, aeroway="parking_position", ref=ref, geometry=LineString(coords))
    index = StandGeometryIndex(AirportGraph(graph, Proj("EPSG:32650")))
    event = datetime(2024, 6, 1, tzinfo=timezone.utc)

    def candidates(samples):
        observations = []
        for seconds, y in samples:
            lon, lat = transform.transform(450020, 4428000 + y)
            observations.append(
                FlightObservation(
                    flight_id="T",
                    longitude=lon,
                    latitude=lat,
                    timestamp=event
                    + timedelta(seconds=seconds if movement == "departure" else -seconds),
                )
            )
        if movement == "arrival":
            observations.reverse()
        return index.candidates(
            Flight(flight_id="T", observations=tuple(observations), movement=movement)
        )

    # First point close enough (<= 8m) with >= 8m margin succeeds immediately.
    assert [c.stand for c in candidates([(0, 1)])] == ["A"]
    # Point equidistant between A (y=1) and B (y=24) has margin 1m < 5m and is rejected.
    assert candidates([(0, 12), (1, 12)]) == []
    # Points beyond the 5-minute window from the trajectory anchor are ignored.
    assert candidates([(0, 100), (301, 1), (302, 1)]) == []
    # Single non-first point requires 2 consecutive matching points.
    assert candidates([(0, 100), (10, 1)]) == []
    # Two consecutive points within 25m and >= 5m margin (dA=9, dB=14, margin=5) succeed.
    result = candidates([(0, 100), (10, 10), (20, 10)])
    assert result[0].stand == "A"
    assert result[0].consecutive_points == 2
