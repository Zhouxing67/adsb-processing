from collections import Counter
from datetime import timedelta

import networkx as nx
import pytest
from flight_builders import DEFAULT_START_UTC, make_flight
from pyproj import Proj, Transformer
from shapely.geometry import LineString
from sqlalchemy import text

from airport_surface import AirportGraph, graph_id
from flight.stand_stops import StopConfig
from flight.turnaround_store import stand_reviews
from match_pipeline.recovery import record_quality
from match_pipeline.recovery_rehearsal import rehearse_recovery
from match_pipeline.turnaround_persistence import save_screening
from match_pipeline.turnaround_preview import preview_turnarounds
from path_map import Matcher, MatchOutcome
from path_map.models import MatchDiagnostics
from path_map.path import DirectedEdge, Path


@pytest.mark.parametrize("direction,blocked", [("18R", False), ("36L", True)])
def test_replacement_and_rollback(flight_database_factory, monkeypatch, direction, blocked):
    projection = Proj("EPSG:32650")
    inverse = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)
    coords = [inverse.transform(450000 + 100 * i, 4428000) for i in range(11)]
    graph = nx.MultiGraph()
    for i, pos in enumerate(
        [inverse.transform(450000, 4430000), coords[0], coords[5], coords[-1]], 1
    ):
        graph.add_node(str(i), pos=pos)
    for a, b, kind, ref in [
        ("1", "2", "runway", "18R/36L"),
        ("2", "3", "taxiway", "T"),
        ("3", "4", "parking_position", "S1"),
    ]:
        graph.add_edge(
            a,
            b,
            aeroway=kind,
            ref=ref,
            geometry=LineString([graph.nodes[a]["pos"], graph.nodes[b]["pos"]]),
        )
    airport = AirportGraph(graph, projection)
    matcher = Matcher(airport)
    identity = graph_id(airport)
    path = Path(airport, [DirectedEdge("2", "3", 0), DirectedEdge("3", "4", 0)])
    arrival = make_flight(
        "a",
        coords + coords[-1:],
        movement="arrival",
        runway=direction,
        dst_name="test",
        a_num="ABC",
        actual_arr=DEFAULT_START_UTC,
        observation_metadata=[{"groundspeed": v} for v in [20] * 10 + [0, 0]],
    )
    later = DEFAULT_START_UTC + timedelta(hours=1)
    departure = make_flight(
        "d",
        coords[::-1],
        movement="departure",
        stand="S1",
        org_name="test",
        a_num="ABC",
        start_time=later,
        actual_dep=later,
    )
    db = flight_database_factory([arrival, departure]).postgres
    with db.session(write=True) as session:
        session.execute(
            text("""
            INSERT INTO flight_match_results(graph_id,movement,flight_id,status,failure_type)
            VALUES (:graph,'arrival','a','failed','missing_od')
        """),
            {"graph": identity},
        )
    preview = preview_turnarounds(db, airport, "test", stop_config=StopConfig())
    save_screening(db, airport, preview)
    (review,) = stand_reviews(db, airport="test", graph_id=identity).values()

    def rematch(matcher, batch):
        assert [item.stand for _, item in batch] == [None, "S1"]
        yield MatchOutcome("a", 12, 0, failure_type="missing_od")
        yield MatchOutcome.succeeded(
            "a",
            path,
            observation_count=12,
            elapsed_seconds=0,
            stand_ref="S1",
            runway_ref=direction,
            diagnostics=MatchDiagnostics(phase1_result="incomplete_od", stage="od_bounded"),
        )

    monkeypatch.setattr("match_pipeline.recovery_rehearsal.match_batch", rematch)
    result = rehearse_recovery(db, matcher, review)
    counts: Counter[str] = Counter()
    record_quality(counts, result)
    assert counts["blocked" if blocked else "constraint_only_warning"] == 1
    assert counts["block_runway_direction_conflict"] == int(blocked)
    assert stand_reviews(db, airport="test", graph_id=identity) == {review.arrival_pk: review}
    with db.session() as session:
        assert session.scalar(text("SELECT status FROM flight_match_results")) == "failed"
        assert session.scalar(text("SELECT count(*) FROM flight_turnarounds")) == 1
