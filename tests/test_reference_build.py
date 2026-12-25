from dataclasses import replace
from datetime import timedelta

import pytest
from flight_builders import DEFAULT_START_UTC as T
from flight_builders import make_flight
from reference_builders import reference_graph
from sqlalchemy import text

from airport_surface import graph_id
from airport_surface.runway_direction import RunwayAxis
from match_pipeline import reference_build as build
from path_map.kinematic_quality import TimedPoint
from path_map.window_quality import Window, assess_window
from route_library.models import serialize_edges


@pytest.mark.parametrize("arrival", [True, False])
def test_window(arrival):
    end = T + timedelta(seconds=40)
    axis = RunwayAxis("18R", "36L", (0, 200), (0, -200))
    w = Window(arrival, T if arrival else end, end if arrival else T, (400, 0), axis, 400)
    xs = [0, 100, 200, 300, 400]
    points = [
        TimedPoint(T + timedelta(seconds=i * 10), x, 0)
        for i, x in enumerate(xs if arrival else reversed(xs))
    ]
    assert not assess_window(w, points)[0]
    assert not assess_window(replace(w, stand=(480, 0)), points)[0]
    assert "stand_distance" in assess_window(replace(w, stand=(481, 0)), points)[0]
    assert (
        "bounded_endpoint_support"
        in assess_window(replace(w, stand=(456, 0), bounded=True), points)[0]
    )
    assert "few_points" in assess_window(w, points[:-1])[0]
    assert "length_duration" in assess_window(replace(w, length_m=1646), points)[0]
    points[2] = TimedPoint(points[2].timestamp, 2000, 0)
    assert "window_jump" in assess_window(w, points)[0]


def test_references(flight_database_factory, monkeypatch):
    graph, coords, path = reference_graph()
    flights = [
        make_flight(i, coords, movement="arrival", stand="S1", runway="18R", dst_name="test")
        for i in ("a", "b", "c", "d")
    ]
    db = flight_database_factory(flights).postgres
    params = dict(g=graph_id(graph), edges=serialize_edges(path.edges), t=T)
    with db.session(write=True) as s:
        for sql in [
            """INSERT INTO route_library(route_id,graph_id,movement,stand_ref,runway_ref,
            runway_interface_node,edges_json,edge_count,total_length_m,anomaly_status)
            VALUES ('route',:g,'arrival','S1','18R','2',:edges,2,1000,'passed')""",
            """INSERT INTO flight_match_results(graph_id,movement,flight_id,status,stand_ref,
            runway_ref,edges_json,route_id,coverage_ratio,max_gap_m,diagnostics)
            SELECT :g,movement,flight_id,'success',stand,runway,:edges,'route',1,0,
            jsonb_build_object('stage',case flight_id when 'c' then 'inferred'
             when 'd' then 'od_bounded' else 'trajectory' end) FROM flights""",
            """INSERT INTO flight_enrichments(flight_pk,airport,graph_id,source_updated_at,
            track_role,evidence_json) SELECT flight_pk,'test',:g,updated_at,'single','{}'
            FROM flights""",
            """INSERT INTO flight_surface_timings(flight_pk,airport,graph_id,source_updated_at,
            movement,aldt,runway_exit,aibt,block_source_tier,sample_tier,uses_post_hoc_track,
            uses_paired_turnaround,evidence_json)
            SELECT flight_pk,'test',:g,updated_at,movement,:t - interval '60 seconds',:t,
            :t + interval '100 seconds',case flight_id when 'b' then 'model_estimated'
            else 'track_observed' end,'estimated',false,false,
            '{"runway_exit":{"source":"track_observed","method":"crossing"},
              "aibt":{"method":"transition"}}' FROM flights""",
        ]:
            s.execute(text(sql), params)

    def run(write=True):
        return build.build_references(db, graph, "test", write=write)

    def current():
        with db.session() as s:
            return s.execute(
                text("""SELECT stem_id,reference_count,trajectory_count,
            od_bounded_count FROM stem_reference_counts""")
            ).all()

    preview = run(False)
    assert not current()
    assert preview["totals"]["admitted"] == 2, preview
    assert preview["totals"]["unknown_stage"] == preview["totals"]["unsupported_block"] == 1
    assert run() == preview
    original = current()
    assert len(original) == 1 and tuple(original[0][1:]) == (2, 1, 1)
    assert run() == preview and current() == original

    def fail(*args):
        raise RuntimeError("rollback")

    with monkeypatch.context() as patch:
        patch.setattr(build, "save_parts", fail)
        with pytest.raises(RuntimeError, match="rollback"):
            run()
    assert current() == original
    for statement in [
        "UPDATE flight_match_results SET route_id=NULL WHERE flight_id='d'",
        "UPDATE flights SET stand='S2' WHERE flight_id='b'",
        "UPDATE route_library SET status='rejected'",
    ]:
        with db.session(write=True) as s:
            s.execute(text(statement))
        assert not current()
        report = run()
        if "rejected" in statement:
            assert report["exact"] == report["stems"] == report["links"] == 0
            assert not current()
        else:
            assert current()[0][1] == 1

    with db.session(write=True) as s:
        s.execute(text("UPDATE route_library SET status='candidate'"))
    assert run()["exact"] == 1
    with db.session(write=True) as s:
        s.execute(text("DELETE FROM route_library WHERE status='candidate'"))
    assert not current()
    with monkeypatch.context() as patch:
        patch.setattr(build, "save_parts", fail)
        with pytest.raises(RuntimeError, match="rollback"):
            run()
    assert not current()
    assert run()["exact"] == 0
    with db.session() as s:
        assert s.scalar(text("SELECT count(*) FROM flight_match_quality")) == 4
        assert not s.scalar(text("SELECT count(*) FROM route_decompositions"))
