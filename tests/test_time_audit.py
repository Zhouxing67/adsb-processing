from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, Mock

import networkx as nx
import pytest
from flight_builders import make_flight
from pyproj import Proj, Transformer
from shapely.geometry import LineString
from sqlalchemy import text

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.airport_surface.runway.direction import DirectedAxis, RunwayAxis
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.timing.models import TimeFlight
from adsb_processing.flight.timing.runway import EventEstimate
from adsb_processing.flight.turnaround import Event
from adsb_processing.flight.turnaround.stops import StopPoint
from adsb_processing.surface_enrichment.shared.geometry import runway_time_point
from adsb_processing.surface_enrichment.timing import audit
from adsb_processing.surface_enrichment.timing.audit import (
    HeightBaseline,
    audit_times,
    block_event,
    departure_source,
    height_sample,
)

START = datetime(2024, 7, 31, 23, 59, 58, tzinfo=UTC)
ARR = TimeFlight(Event(1, "ABC", "arrival", START, "A"), "2024-07", "36", False)
DEP = TimeFlight(Event(2, "ABC", "departure", START, "A"), "2024-07", "18", False)


def test_departure_source_uses_distinct_positions_and_time_order():
    def fix(i, speed, deleted=True):
        return TimedFix(START + timedelta(seconds=i), 116 + i / 1000, 40, speed, 0, deleted)

    assert departure_source([fix(0, 31)]) == "all_above_30"
    assert departure_source([fix(0, 30)] * 6) == "sparse_without_stop"
    assert departure_source([fix(0, 2), fix(1, 31)]) == "sparse_with_stop"
    assert departure_source([fix(i, 3) for i in range(6)]) == "other_deletion"
    assert departure_source([fix(0, 2), fix(1, 4, False)]) == "earlier_slow_deleted"
    assert departure_source([fix(0, 4, False), fix(1, 2)]) == "moving_no_earlier_slow"
    assert departure_source([fix(0, 2, False)]) == "slow_start"


def test_project_both_directions_and_retain_extensions():
    axis = RunwayAxis("36", "18", (1, 5), (0, 3000))
    raw = TimedFix(START, 116, 40, 100, 12, True)
    a = runway_time_point(DirectedAxis.orient(axis, "36"), raw, (21, -995))
    b = runway_time_point(DirectedAxis.orient(axis, "18"), raw, (21, -995))
    assert (a.along_m, a.lateral_m, b.along_m, b.lateral_m) == (-1000, -20, 4000, 20)
    assert a.speed_kt == 100 and a.altitude_m == 12
    with pytest.raises(ValueError):
        DirectedAxis.orient(axis, "01")


def test_rolling_median_and_sparse_fallback():
    baseline = HeightBaseline(
        [
            (START + timedelta(minutes=i), h)
            for i, h in [(0, 50), (30, 10), (45, 20), (-60, 40), (60, 30), (120, 200)]
        ]
    )
    assert baseline.at(START) == 30
    assert baseline.at(START + timedelta(minutes=61)) == 30
    assert baseline.at(START + timedelta(hours=6)) is None
    assert baseline.at(None) is None


def test_height_vote_is_a_single_median_excluding_zero_and_conflict():
    proj = Proj("EPSG:32650")
    graph = AirportGraph(nx.MultiGraph(), proj)
    axis = DirectedAxis((450000, 4428000), (0, 1), 3000)
    lon, lat = graph.to_wgs84.transform(450000, 4428800)
    points = [
        TimedFix(START + timedelta(seconds=t), lon, lat, 100, h, True)
        for t, h in [(0, 0), (1, 12), (2, 14), (3, 90), (3, 80)]
    ]
    assert height_sample(graph.metric, axis, ARR, points) == 13


def test_terminal_brackets_use_actual_adjacent_move_and_first_zero():
    anchors = {"A": (0.0, 0.0)}
    points = [
        StopPoint(START + timedelta(seconds=10 * i), 0, 0, v) for i, v in enumerate((6, 1, 0, 0, 7))
    ]
    arrival = block_event(ARR, points[:-1], anchors)
    assert arrival.lower == START and arrival.time == points[2].timestamp
    departure = block_event(DEP, points[1:], anchors)
    assert departure.lower == points[3].timestamp and departure.time == points[4].timestamp
    assert block_event(ARR, points, anchors).time is None
    assert block_event(ARR, points[:-1], {"A": (0, 0), "B": (4, 0)}).time is None


def test_stream_preserves_deleted_runway_points_but_not_for_blocks(flight_database_factory):
    proj = Proj("EPSG:32650")
    inverse = Transformer.from_proj(proj, "EPSG:4326", always_xy=True)

    def pos(y):
        return inverse.transform(450000, 4428000 + y)

    g = nx.MultiGraph()
    for i, y in enumerate((0, 3000), 1):
        g.add_node(str(i), pos=pos(y))
    g.add_edge("1", "2", aeroway="runway", ref="18/36", geometry=LineString([pos(0), pos(3000)]))
    graph = AirportGraph(g, proj)
    arrival = make_flight(
        "a",
        [pos(-700), pos(-235)],
        movement="arrival",
        runway="36",
        dst_name="test",
        start_time=START,
        actual_arr=START + timedelta(seconds=15),
        observation_metadata=[{"groundspeed": 90.3}] * 2,
    )
    other = make_flight(
        "elsewhere", [pos(-700), pos(-235)], movement="arrival", dst_name="other", runway="36"
    )
    db = flight_database_factory([arrival, other]).postgres
    with db.session(write=True) as session:
        session.execute(
            text("""
            UPDATE adsb_observations SET deleted=true WHERE flight_pk=(
                SELECT flight_pk FROM flights WHERE flight_id='a')
        """)
        )
    result = audit_times(db, graph, "test", half_widths={"36": 30, "18": 30})
    assert result["population"]["flights"] == result["arrival"]["total"] == 1
    assert result["arrival"]["wheel"] == 1
    assert result["arrival"]["block"] == 0
    with db.session() as session:
        assert session.scalar(text("SELECT count(*) FROM adsb_observations WHERE deleted")) == 2


@pytest.mark.parametrize("inverted", [False, True])
def test_pair_order_gates_both_triples(flight_database_factory, monkeypatch, inverted):
    g = nx.MultiGraph()
    coords = [(116.0, 40.0), (116.0, 40.03)]
    for i, pos in enumerate(coords, 1):
        g.add_node(str(i), pos=pos)
    g.add_edge("1", "2", aeroway="runway", ref="18/36", geometry=LineString(coords))
    graph = AirportGraph(g, Proj("EPSG:32650"))
    later = START + timedelta(hours=1)
    arr = make_flight(
        "arr",
        coords,
        movement="arrival",
        runway="36",
        dst_name="test",
        a_num="AB",
        actual_arr=START,
    )
    dep = make_flight(
        "dep",
        coords,
        movement="departure",
        runway="18",
        org_name="test",
        a_num="AB",
        actual_dep=later,
    )
    db = flight_database_factory([arr, dep]).postgres

    def estimate(t):
        return EventEstimate(t, "fixture", "track_observed", "medium", None, None)

    def edge(points, *, movement, event_hint, **kwargs):
        return estimate(event_hint + timedelta(minutes=1 if movement == "arrival" else -1))

    def block(flight, *args):
        minutes = 30 if flight.event.movement == "arrival" else (20 if inverted else 40)
        return estimate(START + timedelta(minutes=minutes))

    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.timing.audit.estimate_wheel",
        lambda points, **kw: estimate(kw["event_hint"]),
    )
    monkeypatch.setattr("adsb_processing.surface_enrichment.timing.audit.estimate_edge", edge)
    monkeypatch.setattr("adsb_processing.surface_enrichment.timing.audit.block_event", block)
    result = audit_times(db, graph, "test", half_widths={"18": 30, "36": 30})
    assert result["population"]["selected_pairs"] == 1
    (source,) = result["departure_source"]
    assert result[f"entry/{source}"] == result["edge/departure"] == {"fixture": 1}
    assert result["population"]["inverted_pairs"] == int(inverted)
    assert result["population"]["six_events"] == int(not inverted)
    for movement in ("arrival", "departure"):
        assert result[movement]["ordered_triple"] == int(not inverted)


def test_audit_projects_once_before_active_runway_and_replay_selection(monkeypatch):
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))
    axis = RunwayAxis("18", "36", (450000, 4428000), (0, 3000))
    fixes = [
        TimedFix(START + timedelta(seconds=i), 116 + i / 1000, 40, speed, 0, deleted)
        for i, (speed, deleted) in enumerate(
            [(0, True), (None, True), (30, False), (30.1, False), (2, True)]
        )
    ]
    coords = graph.metric.project_points(fixes)
    project = Mock(wraps=graph.metric.project_points)
    monkeypatch.setattr(graph.metric, "project_points", project)
    monkeypatch.setattr(audit, "build_runway_axes", lambda g: {"18": axis})
    monkeypatch.setattr(audit, "time_flights", lambda *args: {2: DEP})
    monkeypatch.setattr(audit, "shared_tracks", lambda *args: [])
    monkeypatch.setattr(
        audit, "time_tracks", lambda *a, **kw: [] if "min_speed_kt" in kw else [(2, fixes)]
    )
    block = Mock(wraps=block_event)
    runway = Mock(wraps=runway_time_point)
    monkeypatch.setattr(audit, "block_event", block)
    monkeypatch.setattr(audit, "runway_time_point", runway)
    audit_times(MagicMock(), graph, "test", half_widths={"18": 30})
    project.assert_called_once_with(fixes)
    assert [c.args[1:] for c in runway.call_args_list] == list(zip(fixes, coords, strict=True))
    active, replay = (c.args[1] for c in block.call_args_list)

    def expected(indices):
        return [StopPoint(fixes[i].timestamp, *coords[i], fixes[i].speed_kt) for i in indices]

    assert active == expected([2, 3])
    assert replay == expected([0, 1, 2, 4])
