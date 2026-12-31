from collections import Counter
from dataclasses import replace
from datetime import timedelta
from math import atan2, degrees
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import networkx as nx
import pytest
from flight_builders import DEFAULT_START_UTC as START
from flight_builders import make_flight
from pyproj import Proj
from shapely.geometry import LineString
from sqlalchemy import text

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.airport_surface.runway.direction import RunwayAxis
from adsb_processing.airport_surface.runway.evidence import RunwayFix
from adsb_processing.airport_surface.runway.segments import runway_segments
from adsb_processing.flight import MatchPoint, MatchTrack
from adsb_processing.flight.recovery.runway_reader import RunwayRow, failed_runway_targets
from adsb_processing.surface_enrichment.recovery.runway import (
    audit_direction,
    audit_runways,
    project_fix,
    replay_runways,
    segment_candidate,
)

ROW = RunwayRow(1, "arrival", "36", START, START, 116.0, 40.0, 100.0, 0.0)
AXIS = RunwayAxis("36", "18", (0.0, 0.0), (0.0, 3000.0))
P = RunwayFix(START, 0, 100, 100, 0)
Q = RunwayFix(START + timedelta(seconds=10), 0, 550, 90, 0)


def test_segment_selection_ignores_label_and_outside_fixes():
    outside = replace(P, timestamp=START - timedelta(seconds=5), x_m=500)
    runs = runway_segments([AXIS], [Q, P, outside, P])
    assert segment_candidate(runs, replace(ROW, runway="18")) == ("36", "supported")
    assert segment_candidate(runs, replace(ROW, movement="departure")) == (None, "opposite")
    assert segment_candidate(runs, replace(ROW, event=None)) == (None, "off_time")
    assert segment_candidate(runs + runs, ROW) == (None, "multiple")
    assert runs[0].count == 2
    reverse = runway_segments(
        [AXIS], [replace(P, y_m=550, track_deg=180), replace(Q, y_m=100, track_deg=180)]
    )
    assert segment_candidate(reverse, ROW) == ("18", "supported")


@pytest.mark.parametrize(
    "points",
    [
        [P, replace(Q, y_m=2500)],
        [P, replace(Q, y_m=90)],
        [P, replace(Q, timestamp=START + timedelta(seconds=31), y_m=1600)],
        [P, replace(P, track_deg=180), Q],
        [P, replace(P, timestamp=START + timedelta(seconds=5), speed_kt=10), Q],
        [P, replace(P, timestamp=START + timedelta(seconds=5), track_deg=None), Q],
    ],
)
def test_discontinuous_fixes_never_form_a_run(points):
    assert not runway_segments([AXIS], points)


@pytest.mark.parametrize(
    "refs,direction,expected",
    [
        ({"36"}, None, "exact_direction"),
        ({"18", "36"}, None, "axis_only"),
        ({"18", "36"}, "36", "exact_direction"),
        ({"18", "36"}, "18", "direction_conflict"),
        ({"18"}, None, "od_mismatch"),
    ],
)
def test_replay_verifies_path_instead_of_echoed_input(monkeypatch, refs, direction, expected):
    item = MatchTrack("a", (MatchPoint(116.0, 40.0),), movement="arrival", stand="A")
    repo = Mock()
    repo.match_tracks_batch.return_value = {"a": item}
    repo.chronological_flights_batch.return_value = {}

    def match(matcher, batch):
        assert batch[0][1] is item and batch[1][1].runway == "36"
        assert batch[1][1].points is item.points
        yield SimpleNamespace(failure_type="missing_od")
        od = SimpleNamespace(
            stand_ref="A", runway_refs=refs, movement="arrival", runway_direction=direction
        )
        path = MagicMock(od=od, has_closed_loop=False, reversals=())
        path.__len__.return_value = 2
        yield SimpleNamespace(
            status="success", failure_type=None, runway_ref="36", path=path, diagnostics=None
        )

    monkeypatch.setattr("adsb_processing.surface_enrichment.recovery.runway.match_batch", match)
    diagnostics: Counter[str] = Counter()
    assert replay_runways(repo, Mock(), "arrival", {"a": "36"}, diagnostics=diagnostics) == {
        expected: 1
    }
    assert diagnostics["blocked"] == diagnostics["block_no_observations"] == 1
    assert diagnostics["block_runway_direction_conflict"] == int(expected == "direction_conflict")
    assert item.runway is None


def test_true_north_is_projected_with_correct_sign():
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))
    fix = project_fix(graph.metric, ROW)
    x, y = graph.project.transform(116, 40.0001)
    assert fix.track_deg == pytest.approx(degrees(atan2(x - fix.x_m, y - fix.y_m)), abs=1e-5)


@pytest.mark.parametrize(
    "last,expected",
    [
        (Q, "consistent"),
        (replace(Q, y_m=50), "backtrack"),
        (replace(Q, timestamp=START + timedelta(seconds=76)), "long_span"),
        (replace(Q, speed_kt=101), "flat"),
        (replace(Q, speed_kt=110), "opposite"),
    ],
)
def test_speed_and_progress_are_independent_of_label(last, expected):
    assert audit_direction([AXIS], [last, P, P], replace(ROW, runway="18")) == ("36", expected)


def test_reverse_mixed_and_unresolved_directions():
    points = [replace(P, track_deg=180, y_m=900), replace(Q, track_deg=180)]
    assert audit_direction([AXIS], points, ROW) == ("18", "consistent")
    later = [replace(p, timestamp=p.timestamp + timedelta(seconds=30)) for p in (P, Q)]
    assert audit_direction([AXIS], points + later, ROW) == (None, "ambiguous")
    assert audit_direction([AXIS], [P, Q, points[0]], ROW) == (None, "insufficient")
    assert audit_direction(
        [AXIS], [P, Q, replace(P, timestamp=START - timedelta(seconds=2), track_deg=180)], ROW
    ) == ("36", "mixed")
    assert audit_direction([AXIS], [P, Q], replace(ROW, event=None)) == ("36", "off_time")


def test_soft_deletion_is_isolated_and_active_timestamp_wins(flight_database_factory):
    network = nx.MultiGraph()
    coords = [(116.0, 40.0), (116.0, 40.03)]
    for i, xy in enumerate(coords, 1):
        network.add_node(str(i), pos=xy)
    network.add_edge("1", "2", aeroway="runway", ref="18/36", geometry=LineString(coords))
    graph = AirportGraph(network, Proj("EPSG:32650"))
    flight = make_flight(
        "a",
        [(116.0, 40.001), (116.0, 40.005)],
        movement="arrival",
        dst_name="test",
        actual_arr=START,
        runway="36",
        observation_metadata=[{"groundspeed": speed, "track": 0} for speed in (100, 80)],
    )
    duplicates = [
        make_flight(
            key,
            [(116.0, 40.01 + i / 1000) for i in range(6)],
            movement="arrival",
            dst_name="test",
            actual_arr=START + timedelta(minutes=minutes),
            a_num="ABC",
        )
        for key, minutes in (("x", 0), ("y", 45))
    ]
    db = flight_database_factory([flight, *duplicates])

    def counts():
        return audit_runways(db.postgres, graph, "test")["arrival"]

    assert counts()["insufficient"] == 1
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
            UPDATE adsb_observations SET deleted=true
            WHERE flight_pk=(SELECT flight_pk FROM flights WHERE flight_id='a')
        """)
        )
    assert counts()["strict_agree"] == 1
    report = audit_runways(db.postgres, graph, "test")
    assert report["shared_primary"]["insufficient"] == 1
    assert report["shared_secondary"]["insufficient"] == 1
    assert report["links"]["incomplete"] == 1
    assert report["shared_groups"] == {"none": 1}
    assert report["segments_arrival"]["agree"] == 1
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
            INSERT INTO adsb_observations(flight_pk,ts,rk,longitude,latitude)
            SELECT flight_pk,ts+interval '5 seconds',rk,longitude,latitude
            FROM adsb_observations WHERE deleted ORDER BY ts LIMIT 1
        """)
        )
    assert audit_runways(db.postgres, graph, "test")["segments_arrival"]["none"] == 1
    with db.postgres.session(write=True) as session:
        assert (
            session.execute(
                text("SELECT count(*) FROM adsb_observations WHERE deleted")
            ).scalar_one()
            == 2
        )
        session.execute(
            text("""
            INSERT INTO adsb_observations(flight_pk,ts,rk,longitude,latitude)
            SELECT flight_pk,ts,rk,longitude,latitude FROM adsb_observations WHERE deleted LIMIT 1
        """)
        )
    assert counts()["insufficient"] == 1


def test_replay_targets_exclude_review_conflicts_and_success_elsewhere(flight_database_factory):
    flights = [
        make_flight(k, [(116.0, 40.0)], movement="arrival", stand="A")
        for k in ("eligible", "protected", "other", "historical", "conflict")
    ]
    db = flight_database_factory(flights)
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
            INSERT INTO flight_match_results(graph_id,movement,flight_id,status,failure_type)
            SELECT 'current',movement,flight_id,'failed','missing_od' FROM flights
        """)
        )
        session.execute(
            text("""
            INSERT INTO route_library(route_id,graph_id,movement,stand_ref,runway_ref,
                runway_interface_node,edges_json,edge_count,total_length_m,support_count)
            VALUES ('r-old','old','arrival','A','01','2','[["1","2",0]]',1,10.0,1)
        """)
        )
        session.execute(
            text("""
            INSERT INTO flight_match_results(graph_id,movement,flight_id,status,route_id)
            VALUES ('old','arrival','other','success','r-old')
        """)
        )
        session.execute(
            text("""
            UPDATE flight_match_results SET config_json='{"trajectory_only": true}'
            WHERE flight_id='historical'
        """)
        )
        session.execute(text("UPDATE flights SET od_review='{}' WHERE flight_id='protected'"))
        session.execute(
            text("""
            UPDATE flights SET conflict_fields='{"runway": true}' WHERE flight_id='conflict'
        """)
        )
        assert failed_runway_targets(session, "current") == {("arrival", "eligible")}
        assert not failed_runway_targets(session, "other")
