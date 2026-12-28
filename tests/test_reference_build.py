from dataclasses import replace
from datetime import timedelta

import pytest
from flight_builders import DEFAULT_START_UTC as T
from reference_builders import seeded_references
from sqlalchemy import text

from airport_surface.runway.direction import RunwayAxis
from path_map.quality.kinematic import TimedPoint
from path_map.quality.window import Window, assess_window
from surface_enrichment.reference import build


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
    graph, db = seeded_references(flight_database_factory)

    def run(write=True):
        return build.build_references(db, graph, "test", write=write)

    def current():
        with db.session() as s:
            return s.execute(
                text("""
                SELECT d.stem_id,
                       count(*) AS reference_count,
                       count(*) FILTER (WHERE q.stage='trajectory') AS trajectory_count,
                       count(*) FILTER (WHERE q.stage='od_bounded') AS od_bounded_count
                FROM public.route_decompositions d
                JOIN public.flight_surface_routes q
                  ON q.graph_id=d.graph_id AND q.physical_route_id=d.route_id
                WHERE q.admitted
                GROUP BY d.stem_id
                """)
            ).all()

    preview = run(False)
    assert not current()
    assert preview["totals"]["admitted"] == 2, preview
    assert preview["totals"]["unknown_stage"] == preview["totals"]["unsupported_block"] == 1
    assert run() == preview
    original = current()
    from airport_surface import graph_id
    from flight.catalogue import FlightCatalogueRepository, FlightQuery
    from flight.database import StandRepository
    from flight.surface_reader import support_reasons
    from route_library.repository import RouteLibraryRepository
    from route_library.surface import counts_for_routes, path_parts, stem_catalogue

    identity = graph_id(graph)
    assert counts_for_routes(db, identity, ["route", "other"]) == {"route": 2, "other": 0}
    parts = path_parts(db, graph, identity, "route", None)
    assert parts["stem"] and parts["links"] == {} and parts["junction"] is None
    assert parts["stale"] is False
    assert stem_catalogue(db, graph, identity)["stale"] is False
    reasons = support_reasons(db, identity, "route", ["a", "c"])
    assert reasons["arrival", "a"] == [] and "unknown_stage" in reasons["arrival", "c"]
    page, total, _ = FlightCatalogueRepository(db).query_catalogue_page(
        FlightQuery(route_id="route", route_graph_id=identity, reference_only=True),
        result_graph_id=identity,
        limit=1,
    )
    assert total == 2 and len(page) == 1
    assert len(original) == 1 and tuple(original[0][1:]) == (2, 1, 1)
    assert run() == preview and current() == original

    def fail(*args):
        raise RuntimeError("rollback")

    with monkeypatch.context() as patch:
        patch.setattr(build, "save_parts", fail)
        with pytest.raises(RuntimeError, match="rollback"):
            run()
    assert current() == original

    # Application-layer writes mark the build stale while preserving the workbench snapshot.
    StandRepository(db).update_batch([("arrival", "b")], "S2")
    assert stem_catalogue(db, graph, identity)["stale"] is True
    assert counts_for_routes(db, identity, ["route"]) == {"route": 2}
    assert run()["totals"]["admitted"] == 2
    assert stem_catalogue(db, graph, identity)["stale"] is False

    RouteLibraryRepository(db).update_status("route", "rejected")
    assert stem_catalogue(db, graph, identity)["stale"] is True
    report = run()
    assert report["exact"] == report["stems"] == report["links"] == 0
    assert not current()

    RouteLibraryRepository(db).update_status("route", "candidate")
    assert run()["exact"] == 1
    RouteLibraryRepository(db).clear_graph(identity)
    assert stem_catalogue(db, graph, identity)["stale"] is True
    with monkeypatch.context() as patch:
        patch.setattr(build, "save_parts", fail)
        with pytest.raises(RuntimeError, match="rollback"):
            run()
    assert run()["exact"] == 0
    with db.session() as s:
        assert s.scalar(text("SELECT count(*) FROM public.flight_surface_routes")) == 4
        assert not s.scalar(text("SELECT count(*) FROM public.route_decompositions"))
