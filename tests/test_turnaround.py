from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import networkx as nx
import pytest
from flight_builders import make_flight
from pyproj import Proj
from shapely.geometry import LineString
from sqlalchemy import text

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.flight import MatchPoint, MatchTrack
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.observations import FlightObservationRepository
from adsb_processing.flight.recovery.rehearsal import rehearse_stand
from adsb_processing.flight.turnaround import (
    Event,
    Stop,
    TurnaroundConfig,
    mask_arrival_stand,
    screen_turnarounds,
)
from adsb_processing.flight.turnaround.stops import StopCluster, StopConfig
from adsb_processing.flight.turnaround.store import stand_reviews
from adsb_processing.surface_enrichment.turnaround.adapter import stand_rule
from adsb_processing.surface_enrichment.turnaround.batch import save_screening
from adsb_processing.surface_enrichment.turnaround.evidence import (
    cluster_from_fixes,
    cluster_support,
    terminal_cluster,
)
from adsb_processing.surface_enrichment.turnaround.preview import (
    Preview,
    preview_turnarounds,
    replay_supported_arrivals,
)

START = datetime(2024, 7, 31, 15, 30, tzinfo=UTC)
ANCHORS = {"A": (0, 0), "B": (200, 0)}
ARR = Event(1, " b-123 ", "arrival", START, None)
DEP = Event(2, "B-123", "departure", START + timedelta(hours=1), "A")


def screen(*events):
    return screen_turnarounds(events, ANCHORS, shared={}, stand_rule=stand_rule)


def test_cross_month_candidate_does_not_certify_itself():
    (pair,) = screen(DEP, ARR).pairs
    assert (pair.arrival_pk, pair.departure_pk, pair.event_gap_min) == (1, 2, 60)
    assert (pair.candidate_for, pair.stand_candidate) == (1, "A")
    assert pair.tow_status == "insufficient"
    assert pair.reason == "opposite_only"
    assert ARR.stand is None
    (reverse,) = screen(replace(ARR, stand="A"), replace(DEP, stand=None)).pairs
    assert reverse.candidate_for == 2


@pytest.mark.parametrize(
    "minutes,reason",
    [
        (11, "short_interval_risk"),
        (12, "opposite_only"),
        (180, "opposite_only"),
        (181, "long_interval"),
    ],
)
def test_candidate_interval(minutes, reason):
    (pair,) = screen(ARR, replace(DEP, time=START + timedelta(minutes=minutes))).pairs
    assert pair.reason == reason
    assert bool(pair.stand_candidate) == (reason == "opposite_only")


def test_ties_and_shared_tracks_block_skipping():
    extra = replace(ARR, pk=3, time=START + timedelta(minutes=10))
    assert not screen(ARR, DEP, replace(extra, time=DEP.time)).pairs
    assert not screen_turnarounds([ARR, extra, DEP], ANCHORS, shared={3: 4}).pairs
    result = screen(DEP, extra, ARR)
    assert [pair.arrival_pk for pair in result.pairs] == [3]
    assert result.unpaired == {1: "no_adjacent_partner"}
    assert not screen(ARR, replace(DEP, registration=" ")).pairs
    assert not screen(ARR, replace(DEP, time=None)).pairs
    with pytest.raises(ValueError, match="flight_pk"):
        screen(ARR, ARR)


def test_review_in_either_direction_blocks_proposal():
    for events in [(replace(ARR, protected=True), DEP), (ARR, replace(DEP, protected=True))]:
        (pair,) = screen(*events).pairs
        assert pair.reason == "review_or_conflict"
        assert pair.stand_candidate is None
    assert screen(ARR, replace(DEP, stand="unknown")).pairs[0].stand_candidate == "unknown"


def test_overnight_tow_requires_independent_endpoints():
    arrival = replace(ARR, stand="B", stop=Stop(START, (200, 0), 0))
    later = START + timedelta(hours=9)
    departure = replace(DEP, time=later, stop=Stop(later, (0, 0), 0))
    assert screen(arrival, departure).pairs[0].tow_status == "suspected_tow"
    assert screen(arrival, DEP).pairs[0].tow_status == "mismatch_unconfirmed"
    assert screen(replace(ARR, stand="A"), DEP).pairs[0].tow_status == "same_stand"
    masked = mask_arrival_stand(arrival, DEP, ANCHORS, TurnaroundConfig(), stand_rule=stand_rule)
    assert masked.stand_candidate == "A"  # A low-speed fix alone cannot veto a candidate.


@pytest.mark.parametrize("actual,expected", [("A", "od_bounded"), ("B", "different_stand")])
def test_replay_checks_path_od_and_leaves_input_unchanged(monkeypatch, actual, expected):
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))
    arr = replace(ARR, missing_od=True, stop=Stop(START, (0, 0), 0))
    preview = Preview(graph_id(graph), {1: arr, 2: DEP}, {1: "a", 2: "d"}, {}, screen(arr, DEP))
    item = MatchTrack("a", (MatchPoint(116.0, 40.0),), movement="arrival", runway="36")
    repo = Mock()
    repo.match_tracks_batch.return_value = {"a": item}
    repo.chronological_flights_batch.return_value = {}

    def match(matcher, batch):
        assert [flight.stand for _, flight in batch] == [None, "A"]
        assert batch[0][1].points is batch[1][1].points
        yield SimpleNamespace(failure_type="missing_od")
        path = MagicMock(has_closed_loop=False, reversals=())
        path.__len__.return_value = 2
        path.od = SimpleNamespace(
            stand_ref=actual, movement="arrival", runway_refs={"36", "18"}, runway_direction="36"
        )
        yield SimpleNamespace(
            status="success",
            failure_type=None,
            stand_ref="A",
            path=path,
            diagnostics=SimpleNamespace(stage="od_bounded"),
        )

    monkeypatch.setattr("adsb_processing.surface_enrichment.turnaround.preview.match_batch", match)
    matcher = Mock(airport_graph=graph)
    diagnostics: Counter[str] = Counter()
    assert replay_supported_arrivals(repo, matcher, preview, diagnostics=diagnostics) == {
        expected: 1
    }
    assert (
        diagnostics["assessed"]
        == diagnostics["blocked"]
        == diagnostics["block_no_observations"]
        == 1
    )
    assert diagnostics["block_stand_mismatch"] == int(actual != "A")
    assert item.stand is None
    with pytest.raises(ValueError, match="same graph"):
        replay_supported_arrivals(repo, matcher, replace(preview, graph_id="other"))


@pytest.mark.parametrize("movement", ["arrival", "departure"])
def test_intermediate_hold_or_tied_timestamp_is_not_stand_evidence(movement):
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))
    flight = make_flight(
        "hold",
        [(116.0, 40.0)] * 4,
        movement=movement,
        observation_metadata=[{"groundspeed": v} for v in (8, 0, 0, 8)],
    )
    assert terminal_cluster(flight, graph.metric, StopConfig()) is None
    flight.observations[-1].timestamp = flight.observations[-2].timestamp
    flight.observations[0].timestamp = flight.observations[1].timestamp
    assert terminal_cluster(flight, graph.metric, StopConfig()) is None


def test_cluster_geometry_checks_nearest_stand_margin():
    cluster = StopCluster(START, START + timedelta(seconds=10), 20, 0, 2, 1, None)

    def check(ref, anchors):
        return cluster_support(cluster, ref, anchors, near_m=20, margin_m=10)

    assert check("A", ANCHORS) == "near_only"
    assert check("B", ANCHORS) == "outside_anchor"
    assert check("A", {"A": (0, 0), "B": (49, 0)}) == "ambiguous_anchor"
    assert check("A", {"A": (0, 0), "B": (50, 0)}) == "near_only"


def test_database_preview_isolated_by_airport_and_uses_chronological_endpoints(
    flight_database_factory,
):
    network = nx.MultiGraph()
    xy = [(116.0 + i / 1000, 40.0) for i in range(3)]
    for i, pos in enumerate(xy, 1):
        network.add_node(str(i), pos=pos)
    network.add_edge("1", "2", aeroway="parking_position", ref="A", geometry=LineString(xy[:2]))
    network.add_edge("2", "3", aeroway="taxiway", geometry=LineString(xy[1:]))
    graph = AirportGraph(network, Proj("EPSG:32650"))
    assert set(stand_anchors(graph)) == {"A"}
    arr = make_flight(
        "a",
        xy[::-1] + xy[:1],
        movement="arrival",
        dst_name="test",
        a_num="ABC",
        start_time=START,
        actual_arr=START,
        observation_metadata=[{}, {"groundspeed": 8}, {"groundspeed": 0}, {"groundspeed": 0}],
    )
    assert DEP.time is not None
    dep = make_flight(
        "d",
        xy[:1] + xy,
        movement="departure",
        org_name="test",
        a_num="ABC",
        start_time=DEP.time,
        actual_dep=DEP.time,
        stand="A",
        observation_metadata=[{"groundspeed": 1}, {"groundspeed": 0}, {"groundspeed": 8}, {}],
    )
    duplicate = [
        make_flight(key, xy * 2, movement="departure", org_name="test", actual_dep=START, a_num=key)
        for key in ("x", "y")
    ]
    other = make_flight(
        "outside", xy, movement="arrival", dst_name="other", a_num="ABC", actual_arr=START
    )
    db = flight_database_factory([arr, dep, *duplicate, other])
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""INSERT INTO surface_builds(graph_id, airport)
                VALUES (:g, 'test'), ('previous', 'test'), ('elsewhere', 'other')"""),
            {"g": graph_id(graph)},
        )
    result = preview_turnarounds(db.postgres, graph, "test")
    assert len(result.events) == 4
    assert len(result.shared) == 2
    (pair,) = result.screening.pairs
    assert pair.reason == "target_supported"
    audit = preview_turnarounds(db.postgres, graph, "test", stop_config=StopConfig())
    assert audit.screening == result.screening
    for pk in (pair.arrival_pk, pair.departure_pk):
        stop = audit.events[pk].stop
        assert stop and stop.cluster and stop.cluster.transition
        assert stop.cluster.point_count == 2

    def queue():
        return {
            pk: r.stand
            for pk, r in stand_reviews(db.postgres, airport="test", graph_id=audit.graph_id).items()
        }

    with pytest.raises(ValueError, match="cluster-enabled"):
        save_screening(db.postgres, graph, result)
    with db.postgres.session() as session:
        assert not session.scalar(text("SELECT count(*) FROM surface_builds WHERE stale"))
    for _ in range(2):
        save_screening(db.postgres, graph, audit)
    with db.postgres.session() as session:
        assert dict(
            session.execute(
                text("SELECT graph_id, stale_reason FROM surface_builds WHERE stale")
            ).all()
        ) == {audit.graph_id: "screening_updated", "previous": "screening_updated"}
        assert (
            session.execute(text("SELECT count(*) FROM flight_surface_profiles")).scalar_one() == 4
        )
        assert (
            session.execute(
                text("SELECT count(*) FROM flight_surface_profiles WHERE track_role='unresolved'")
            ).scalar_one()
            == 2
        )
        assert (
            session.execute(text("SELECT dwell_min FROM flight_turnarounds")).scalar_one() is None
        )
    assert queue() == {}
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
            INSERT INTO flight_match_results (graph_id,movement,flight_id,status,failure_type)
            VALUES (:graph,'arrival','a','failed','missing_od')
        """),
            {"graph": audit.graph_id},
        )
    expected = {pair.arrival_pk: "A"}
    assert queue() == expected
    review = stand_reviews(db.postgres, airport="test", graph_id=audit.graph_id)[pair.arrival_pk]
    with rehearse_stand(db.postgres, review) as tx:
        assert FlightObservationRepository(tx).flight("arrival", "a").stand == "A"
        with tx.session() as session:
            assert session.scalar(text("SELECT count(*) FROM flight_match_results")) == 0
            assert session.scalar(text("SELECT count(*) FROM flight_turnarounds")) == 0
            assert session.scalar(text("SELECT count(*) FROM flight_surface_profiles")) == 2
    assert queue() == expected
    with pytest.raises(RuntimeError, match="rematch"):
        with rehearse_stand(db.postgres, review):
            raise RuntimeError("rematch failed")
    assert queue() == expected
    with pytest.raises(ValueError, match="stale"):
        with rehearse_stand(db.postgres, replace(review, stand="B")):
            pytest.fail("modified proposal was accepted")
    assert stand_reviews(db.postgres, airport="test", graph_id="other") == {}
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
            UPDATE flight_match_results SET config_json='{"trajectory_only": true}'::jsonb
            WHERE flight_id='a'
        """)
        )
    assert queue() == {}
    assert not preview_turnarounds(db.postgres, graph, "test").events[pair.arrival_pk].missing_od
    with db.postgres.session(write=True) as session:
        session.execute(
            text("UPDATE flight_match_results SET config_json='{}' WHERE flight_id='a'")
        )
    with pytest.raises(ValueError, match="missing turnaround"):
        save_screening(
            db.postgres, graph, replace(audit, screening=replace(audit.screening, pairs=[]))
        )
    assert queue() == expected
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
            INSERT INTO route_library(route_id,graph_id,movement,stand_ref,runway_ref,
                runway_interface_node,edges_json,edge_count,total_length_m,support_count)
            VALUES ('r-other','other','arrival','A','01','2','[["1","2",0]]',1,10.0,1)
        """)
        )
        session.execute(
            text("""
            INSERT INTO flight_match_results (graph_id,movement,flight_id,status,route_id)
            VALUES ('other','arrival','a','success','r-other')
        """)
        )
    assert queue() == {}
    with db.postgres.session(write=True) as session:
        session.execute(text("DELETE FROM flight_match_results WHERE graph_id='other'"))
    assert queue() == expected
    assert db.observations.flight("arrival", "a").stand is None
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
            UPDATE flights SET updated_at=updated_at + interval '1 minute' WHERE flight_id='d'
        """)
        )
    assert queue() == {}
    audit = preview_turnarounds(db.postgres, graph, "test", stop_config=StopConfig())
    save_screening(db.postgres, graph, audit)
    assert queue() == expected
    with pytest.raises(ValueError, match="stale"):
        with rehearse_stand(db.postgres, review):
            pytest.fail("old snapshot was accepted")
    db.stands.update_batch([("arrival", "a")], stand="B")
    assert queue() == {}
    with pytest.raises(ValueError, match="stale screening"):
        save_screening(db.postgres, graph, audit)
    reviewed = preview_turnarounds(db.postgres, graph, "test")
    assert reviewed.screening.pairs[0].reason == "review_or_conflict"


@pytest.mark.parametrize("movement", ["arrival", "departure"])
def test_streamed_stop_cluster_preserves_active_order_and_ties(movement):
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))
    flight = make_flight(
        "stop",
        [(116.0, 40.0)] * 3,
        movement=movement,
        observation_metadata=[{"groundspeed": 0}] * 3,
    )
    fixes = [
        TimedFix(o.timestamp, o.longitude, o.latitude, o.groundspeed, None, False)
        for o in flight.observations
    ]
    expected = terminal_cluster(flight, graph.metric, StopConfig())
    assert expected is not None
    extra = replace(fixes[1], speed_kt=100, deleted=True)
    stream = [fixes[0], extra, *fixes[1:]]
    coords = graph.metric.project_points(stream)
    assert cluster_from_fixes(stream, movement, coords, StopConfig()) == expected
    stream[1] = replace(extra, deleted=False)
    assert cluster_from_fixes(stream, movement, coords, StopConfig()) is None
