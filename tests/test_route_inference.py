from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from flight_builders import DEFAULT_START_UTC as T
from reference_builders import reference_graph, seeded_references
from shapely.geometry import LineString
from sqlalchemy import text

from adsb_processing.airport_surface.runway.direction import RunwayAxis
from adsb_processing.flight.inference_store import Target, replace_results
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.reference_quality import MatchInput
from adsb_processing.flight.surface_reader import read_surface
from adsb_processing.path_map.inference.geometry import Candidate, RouteInferenceResult, compare
from adsb_processing.path_map.quality.kinematic import TimedPoint
from adsb_processing.surface_enrichment.inference import batch
from adsb_processing.surface_enrichment.inference.adapter import prepare
from adsb_processing.surface_enrichment.inference.decision import decide
from adsb_processing.surface_enrichment.reference.build import build_references

A = Candidate("s1", "r1", "l1", 4, LineString([(0, 0), (1000, 0)]))
B = Candidate("s2", "r2", None, 1, LineString([(0, 0), (500, 500), (1000, 0)]))


def test_replace_results_cleans_only_missing_keys_across_batches(flight_database_factory):
    db = flight_database_factory([]).postgres
    with db.session(write=True) as session:
        session.execute(
            text("""
                INSERT INTO surface_builds (graph_id, airport, inference_released)
                VALUES ('g', 'test', true), ('other', 'test', true)
            """)
        )
        # The two graphs share pk 1002. Only its stale metrics in g should be cleared.
        session.execute(
            text("""
                INSERT INTO flight_surface_routes
                    (graph_id, movement, flight_id, flight_pk, source_month, stage,
                     admitted, reject_reasons, inference_metrics)
                SELECT graph_id, 'arrival', pk::text, pk, '2024-07', 'trajectory',
                       false, ARRAY['rejected'], jsonb_build_object('old', pk)
                FROM surface_builds CROSS JOIN generate_series(1, 1002) AS pk
                WHERE graph_id='g' OR pk=1002
            """)
        )

        def row(pk: int):
            return dict(
                graph="g",
                movement="arrival",
                flight_id=str(pk),
                reason="abstained",
                metrics={"version": "v1", "pk": pk},
            )

        def check_results(kept: range) -> None:
            rows = session.execute(
                text("""
                    SELECT flight_pk, inference_reason, inference_metrics,
                           inference_computed_at IS NOT NULL
                    FROM flight_surface_routes WHERE graph_id='g' ORDER BY flight_pk
                """)
            ).all()
            assert len(rows) == 1002
            for pk, reason, metrics, computed in rows:
                if pk in kept:
                    assert (reason, metrics, computed) == ("abstained", row(pk)["metrics"], True)
                else:
                    assert (reason, metrics, computed) == (None, {}, False)

        replace_results(session, "g", (row(pk) for pk in range(1, 1002)))
        check_results(range(1, 1002))
        replace_results(session, "g", [row(1001)])
        check_results(range(1001, 1002))
        replace_results(session, "g", [], algorithm="v2")
        check_results(range(0))
        other = text("SELECT inference_metrics FROM flight_surface_routes WHERE graph_id='other'")
        assert session.scalar(other) == {"old": 1002}
        builds = text("""
            SELECT graph_id, inference_algorithm, inference_released FROM surface_builds
            ORDER BY graph_id
        """)
        assert session.execute(builds).all() == [("g", "v2", False), ("other", None, True)]


def track(xs, arrival=True):
    return prepare(
        [TimedPoint(T + timedelta(seconds=i * 10), float(x), 0) for i, x in enumerate(xs)], arrival
    )


def predict(t, refs=(A, B), risk=False, same=True, seconds=100):
    metrics: dict[str, Any] = dict(stand_m=0.0, runway_m=0.0)
    return decide(t, refs, same_stand=same, risk=risk, seconds=seconds, metrics=metrics)


def test_preprocessing_and_direction():
    t = track([0, 10, 25, 52, 5000, 92, 100])
    assert t.dropped == 1 and [p[0] for p in t.points] == [0, 25, 52, 100]
    assert track([0, 25, 30]).points[-1][0] == 25
    dep = track([1000, 750, 500, 250, 0], False)
    assert dep.points[0][0] == 1000
    assert compare(dep.points, A).back == 1
    assert predict(dep).reason == "track_mismatch"
    assert predict(dep, [replace(A, line=LineString([(1000, 0), (0, 0)]))]).route_id == "r1"
    assert compare([(0, 500)], A).md == 320


def test_stem_and_exact_separation():
    t = track(range(0, 1001, 100))
    best = predict(t)
    assert best == predict(t, [B, A])
    assert (best.grade, best.route_id, best.link_id) == ("high", "r1", "l1")
    assert predict(t, risk=True).grade == "medium"
    duplicate = replace(A, route_id="r3", link_id="l3")
    partial = predict(t, [duplicate, A])
    assert partial.stem_id == "s1" and not partial.route_id and not partial.link_id
    assert predict(t, [replace(duplicate, stem_id="s3"), A]).reason == "ambiguous_stem"
    assert predict(t, []).reason == "no_same_od"
    assert predict(track([0, 100, 200, 300, 400, 500, 600])).route_id is None


def test_risks_precede_scoring_and_prior():
    graph, coords, path = reference_graph()
    match = MatchInput(
        movement="arrival",
        flight_id="x",
        flight_pk=1,
        source_month="06",
        status="failed",
        route_id=None,
        stage="unknown",
        stand_ref="S1",
        runway_ref="18R",
        conflict=False,
        route_status=None,
        anomaly_status=None,
        same_path=None,
        coverage_ratio=None,
        max_gap_m=None,
        track_role="single",
        tow_status="same_stand",
        sample_tier="estimated",
        fresh=True,
        boundary=T,
        block_time=T + timedelta(seconds=100),
        wheel=T - timedelta(seconds=60),
        block_source_tier="track_observed",
        edge_source="track_observed",
        edge_method="crossing",
        block_method="transition",
        fast_deleted=False,
    )
    target = Target(match, ("match_failed",), "no_candidates", False, False, False, False)
    fixes = [
        TimedFix(T + timedelta(seconds=10 * i), x, y, 20, 0, False)
        for i, (x, y) in enumerate(coords)
    ]
    library = {("arrival", "S1", "18R"): [Candidate.from_path("s", "r", None, 10, path)]}
    axes = {"18R": RunwayAxis("18R", "36L", (450000, 4430000), (0, -2000))}

    def run(t=target, points=fixes):
        return batch.evaluate(t, points, graph.metric, {"S1": (451000, 4428000)}, axes, library, {})

    assert run().grade == "high"
    assert run(replace(target, match=replace(match, tow_status="suspected_tow"))).grade == "medium"
    assert (
        run(replace(target, match=replace(match, track_role="secondary"))).reason == "shared_track"
    )
    assert run(replace(target, direction_conflict=True)).reason == "od_conflict"
    assert run(replace(target, match=replace(match, stand_ref=None))).reason == "missing_od"
    assert (
        run(replace(target, match=replace(match, wheel=match.block_time))).reason == "invalid_order"
    )
    assert run(points=list(reversed(fixes))).reason == "excessive_jumps"
    assert (
        run(points=[replace(p, longitude=coords[-1][0], speed_kt=0) for p in fixes[9:]]).reason
        == "local_activity"
    )
    assert (
        run(points=[replace(p, longitude=coords[-1][0]) for p in fixes]).reason == "runway_distance"
    )


@pytest.mark.parametrize("seconds", [60, 3600])
def test_frequency_is_last_resort(seconds):
    empty = track([])
    result = predict(empty, seconds=seconds)
    assert result.method == "frequency_prior" and result.grade == "low"
    assert result.stem_id == "s1" and not result.route_id and not result.link_id
    assert predict(empty, [A]).method is None
    assert predict(empty, [A, replace(B, count=2)]).method is None
    assert predict(empty, same=False).method is None
    assert predict(empty, risk=True).method is None
    assert predict(empty, seconds=59).method is None
    assert predict(empty, seconds=3601).method is None
    assert predict(track([1000, 900, 800, 700])).method is None
    assert predict(track([2000, 2100])).method is None


def test_scoped_inference_no_feedback_and_rollback(flight_database_factory, monkeypatch):
    from adsb_processing.flight.inference_store import release_inferences
    from adsb_processing.route_library.repository import RouteLibraryRepository

    graph, db = seeded_references(flight_database_factory, "abcdexyz")
    with db.session(write=True) as s:
        s.execute(
            text("""UPDATE flight_match_results SET status='failed',route_id=NULL,
          failure_type='no_legal_path' WHERE flight_id IN ('x','z')""")
        )
        s.execute(text("UPDATE flight_match_results SET coverage_ratio=0.1 WHERE flight_id='y'"))
        s.execute(
            text("""UPDATE flight_surface_profiles SET timing_evidence=
            '{"runway_exit":{"reasons":["multiple_crossings"]}}'
            WHERE flight_pk=(SELECT flight_pk FROM flights WHERE flight_id='z')""")
        )

    def build():
        return build_references(db, graph, "test", write=True)

    def run(write=True):
        return batch.build_inferences(db, graph, "test", write=write)

    def visible():
        with db.session() as s:
            return s.execute(
                text("""SELECT flight_id,inferred_route_id,inference_method,inference_reason
                FROM public.flight_surface_routes
                WHERE inference_reason IS NOT NULL ORDER BY flight_id""")
            ).all()

    with pytest.raises(ValueError, match="stale"):
        run()
    base = build()
    assert base["totals"]["admitted"] == 3
    preview = run(False)
    assert not visible()
    assert preview["totals"]["targets"] == 3
    assert preview["by_match"]["success"]["inferred"] == 1
    assert preview["by_match"]["failed"]["inferred"] == 1
    assert run() == run() == preview
    stored = visible()
    identity = preview["graph"]
    with db.session(write=True) as s:
        candidates = text(
            "SELECT flight_id FROM public.flight_surface_routes WHERE is_released_candidate"
        )
        assert not s.execute(candidates).all()
        assert release_inferences(s, identity, batch.VERSION) == 1
        assert s.execute(candidates).scalars().all() == ["y"]
    surface = read_surface(db, identity, "arrival", "y")
    assert surface["stale"] is False
    assert surface["timing"]["events"][1]["source"] == "track_observed"
    assert surface["physical"]["route_id"] == "route"
    assert surface["candidate"]["confidence_grade"] == "high"
    assert read_surface(db, "old", "arrival", "y")["timing"] is None
    assert stored == [
        ("x", "route", "same_od_track", "exact_supported"),
        ("y", "route", "same_od_track", "exact_supported"),
        ("z", None, None, "runway_conflict"),
    ]

    # Exercise the actual writer and schema independently of synthetic topology.
    with db.session() as s:
        stem = s.scalar(text("SELECT stem_id FROM route_decompositions"))
    with monkeypatch.context() as patch:

        def fallback(target, *args):
            if target.match.flight_id == "x":
                return RouteInferenceResult(
                    "splice_with_link", "junction_splice", "low", stem, link_id="l"
                )
            return RouteInferenceResult("shared_neighbor_stem", "adjacent_stand_track", "low", stem)

        patch.setattr(batch, "evaluate", fallback)
        assert run()["totals"]["junction_splice"] == 1
        with db.session() as s:
            assert s.execute(
                text("""SELECT DISTINCT inference_method,inferred_route_id,inferred_link_id
                FROM public.flight_surface_routes
                WHERE inference_method IS NOT NULL ORDER BY inference_method""")
            ).all() == [("adjacent_stand_track", None, None), ("junction_splice", None, "l")]
    assert run() == preview

    def fail(*args):
        raise RuntimeError("rollback")

    with monkeypatch.context() as patch:
        patch.setattr(batch, "evaluate", fail)
        with pytest.raises(RuntimeError, match="rollback"):
            run()
    assert visible() == stored
    assert build() == base
    assert not visible()
    with db.session() as s:
        assert not s.scalar(
            text("SELECT inference_released FROM public.surface_builds WHERE graph_id=:g"),
            {"g": identity},
        )
    assert run() == preview
    with db.session(write=True) as s:
        assert s.scalar(text("SELECT reference_count FROM route_decompositions")) == 3
        assert (
            s.scalar(text("SELECT count(*) FROM flight_match_results WHERE status='failed'")) == 2
        )
        assert release_inferences(s, identity, batch.VERSION) == 1
    RouteLibraryRepository(db).update_status("route", "rejected")
    with pytest.raises(ValueError, match="stale"):
        run()
    # Workbench retains the previous snapshot and flags it stale until rebuilt.
    stale = read_surface(db, identity, "arrival", "y")
    assert stale["stale"] is True
    assert stale["physical"]["stem_id"] is not None
    assert stale["candidate"]["confidence_grade"] == "high"


def test_sparse_prior_only_for_same_stand(flight_database_factory):
    graph, db = seeded_references(flight_database_factory, "abcdefgx", peer=True)
    with db.session(write=True) as s:
        s.execute(
            text("""UPDATE flight_match_results SET status='failed',route_id=NULL,
            failure_type='no_candidates' WHERE flight_id='x'""")
        )
        s.execute(
            text("""UPDATE adsb_observations SET deleted=true WHERE
            flight_pk=(SELECT flight_pk FROM flights WHERE flight_id='x')
            AND ts>:start AND ts<:end"""),
            dict(start=T, end=T + timedelta(seconds=100)),
        )
        s.execute(
            text("""INSERT INTO flight_turnarounds(arrival_flight_pk,departure_flight_pk,
            event_gap_min,tow_status,reason)
            SELECT x.flight_pk,y.flight_pk,120,'same_stand','test'
            FROM flights x CROSS JOIN flights y WHERE x.flight_id='x' AND y.flight_id='peer'""")
        )
    build_references(db, graph, "test", write=True)
    report = batch.build_inferences(db, graph, "test", write=True)
    assert report["totals"]["frequency_prior"] == 1
    with db.session() as s:
        row = s.execute(
            text("""SELECT inferred_stem_id,inferred_route_id,inferred_link_id,confidence_grade
            FROM public.flight_surface_routes WHERE flight_id='x'""")
        ).one()
        assert row.inferred_stem_id
        assert row.inferred_route_id is None and row.inferred_link_id is None
        assert row.confidence_grade == "low"
