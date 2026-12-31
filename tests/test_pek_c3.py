from collections import Counter

import pytest
from reference_builders import seeded_references
from sqlalchemy import text

from adsb_processing.airport_surface import graph_id
from adsb_processing.flight.inference_store import evidence, replace_results
from adsb_processing.path_map.inference.distance import DistanceIndex, prepare_track
from adsb_processing.pek_legacy.inference.comparison import july_fit
from adsb_processing.pek_legacy.inference.engine import Bank
from adsb_processing.pek_legacy.inference.splice import Route, splice
from adsb_processing.surface_enrichment.inference import pek
from adsb_processing.surface_enrichment.inference.batch import build_inferences
from adsb_processing.surface_enrichment.reference.build import build_references


def seed(flight_database_factory, monkeypatch, ids, peer=False):
    graph, db = seeded_references(flight_database_factory, ids, peer=peer)
    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.inference.pek.stand_anchors",
        lambda graph, geographic: {"S1": (116.579695, 40.102112)},
    )
    airport = "北京首都"
    # Align synthetic observations with the historical 18R threshold.
    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.reference.catalog.stand_anchors",
        lambda graph, geographic: {"S1": (116.579695, 40.102112)},
    )
    with db.session(write=True) as s:
        for sql in [
            "UPDATE flights SET dst_name=:airport,actual_arr=start_time-interval '60 seconds'",
            "UPDATE flight_surface_profiles SET airport=:airport",
            """UPDATE adsb_observations o SET longitude=116.569695+
             extract(epoch FROM ts-f.start_time)*0.0001,latitude=40.102112,
             altitude=0,groundspeed=10,deleted=true FROM flights f WHERE o.flight_pk=f.flight_pk""",
        ]:
            s.execute(text(sql), {"airport": airport})
    return graph, db, airport, {"S1": "Apron Nr.1"}


def test_prediction_review_preserves_missing_and_null(flight_database_factory, monkeypatch):
    graph, db, airport, aprons = seed(flight_database_factory, monkeypatch, "ab")
    build_references(db, graph, airport, write=True, stand_aprons=aprons)
    identity = graph_id(graph)
    with db.session(write=True) as s:
        s.execute(
            text("""UPDATE flight_surface_routes SET quality_metrics =
            CASE flight_id WHEN 'a' THEN jsonb_build_object(
                'source_flags', ARRAY['a','b'], 'block_epoch', 0, 'boundary_epoch', NULL,
                'review_reasons', ARRAY['one','two'], 'first_round', 'initial', 'unused', 1)
            ELSE jsonb_build_object('unused', 2) END""")
        )
        full = evidence(s, identity, airport)
        compact = evidence(s, identity, airport, for_prediction=True)
        assert len(full) == 2 and full.keys() == compact.keys()
        for pk, row in full.items():
            assert "unused" in row.review
            assert compact[pk].review == {k: v for k, v in row.review.items() if k != "unused"}
        by_id = {row.match.flight_id: row.review for row in compact.values()}
        assert by_id["b"] == {}
        pek._complete_windows(s, identity, airport, aprons, compact)
        assert by_id["a"]["boundary_epoch"] is None and by_id["a"]["block_epoch"] == 0
        assert by_id["b"]["block_epoch"] - by_id["b"]["boundary_epoch"] == 100


def test_c2_to_inference(flight_database_factory, monkeypatch):
    graph, db, airport, aprons = seed(flight_database_factory, monkeypatch, "abcdefghi", peer=True)
    with db.session(write=True) as s:
        s.execute(text("DELETE FROM flight_match_results WHERE flight_id='g'"))
        s.execute(
            text("""UPDATE flight_match_results SET status='failed',route_id=NULL,
            failure_type='no_candidates' WHERE flight_id IN ('e','h','i')""")
        )
        # h deviates only in the last 335 metres. Full fit fails, cut templates agree.
        s.execute(
            text("""UPDATE adsb_observations o SET latitude=latitude+0.00135
          FROM flights f WHERE f.flight_pk=o.flight_pk AND f.flight_id='h'
          AND extract(epoch FROM ts-f.start_time) BETWEEN 70 AND 90""")
        )
        s.execute(text("UPDATE flights SET org_name='北京首都' WHERE flight_id='peer'"))
        s.execute(text("UPDATE flights SET stand=NULL WHERE flight_id='i'"))
        s.execute(text("UPDATE flight_match_results SET stand_ref=NULL WHERE flight_id='i'"))
        s.execute(
            text("""UPDATE flight_surface_profiles SET stand_candidate='S1',
            stand_source='paired_turnaround',screening_evidence='{"support":"near_transition"}'
            WHERE flight_pk=(SELECT flight_pk FROM flights WHERE flight_id='i')""")
        )
        s.execute(
            text("""INSERT INTO flight_turnarounds
          (arrival_flight_pk,departure_flight_pk,event_gap_min,tow_status,reason)
          SELECT a.flight_pk,b.flight_pk,90,'insufficient','target_supported'
          FROM flights a,flights b WHERE a.flight_id='i' AND b.flight_id='peer'""")
        )
        s.execute(text("""UPDATE flights SET source_month='2024-12' WHERE flight_id='e'"""))
    from adsb_processing.surface_enrichment.inference import batch as inference
    from adsb_processing.surface_enrichment.reference import build as reference

    with db.session() as s:
        ids = dict(s.execute(text("SELECT flight_id,flight_pk FROM flights")).all())
    requested = set()
    tracks = reference.time_tracks

    def record_reads(session, airport, keys, **kwargs):
        requested.update(keys)
        return tracks(session, airport, keys, **kwargs)

    monkeypatch.setattr(reference, "time_tracks", record_reads)
    build_references(db, graph, airport, write=True, stand_aprons=aprons)
    assert ids["a"] in requested
    assert requested.isdisjoint(ids[k] for k in "ehi")
    requested.clear()
    monkeypatch.setattr(inference, "time_tracks", record_reads)
    preview = build_inferences(db, graph, airport, stand_aprons=aprons)
    assert ids["i"] in requested  # OD resolved by paired stand fallback
    assert preview["donors"] == 4 and preview["unmatched_jobs"] == 2, preview
    assert preview["totals"]["targets"] == 4
    assert preview["totals"]["high"] == 2, preview
    with db.session() as s:
        assert not s.scalar(
            text(
                "SELECT count(*) FROM public.flight_surface_routes"
                " WHERE inference_reason IS NOT NULL"
            )
        )
    assert build_inferences(db, graph, airport, write=True, stand_aprons=aprons) == preview
    with db.session() as s:
        rows = s.execute(
            text("""SELECT flight_id,inference_method,inferred_route_id,inference_metrics
            FROM public.flight_surface_routes
            WHERE inference_reason IS NOT NULL ORDER BY flight_id""")
        ).all()
        assert [r[0] for r in rows] == ["c", "e", "h", "i"]
        assert rows[2][1:3] == ("stem_recheck", None)
        assert rows[2][3]["pooled"]["support"] == 4
        assert rows[2][3]["source"] == "主段复核推断"
        assert rows[3][3]["grade"] == "中" and "过站推断机位" in rows[3][3]["source_flags"]
        assert s.scalar(text("SELECT stand FROM flights WHERE flight_id='i'")) is None
        for _, method, route, metrics in rows[:2]:
            assert method == "same_od_track" and route == "route"
            assert metrics["workflow"] == "july" and metrics["nt"] == 4
            assert metrics["donor"] and metrics["fit"]["md"] == 0
        assert (
            s.scalar(text("SELECT count(*) FROM flight_match_results WHERE status='failed'")) == 3
        )
        assert not s.scalar(
            text("SELECT count(*) FROM public.flight_surface_routes WHERE is_released_candidate")
        )

    with db.session(write=True) as s:
        s.execute(
            text(
                "UPDATE flight_surface_profiles SET stand_candidate=NULL, "
                "stand_source=NULL WHERE flight_pk=:pk"
            ),
            {"pk": ids["i"]},
        )
        before = s.scalar(text("SELECT xmin::text FROM flight_surface_routes WHERE flight_id='a'"))
    requested.clear()
    report = build_inferences(db, graph, airport, write=True, stand_aprons=aprons)
    assert ids["i"] not in requested and report["totals"]["od_unresolved"] == 1
    with db.session() as s:
        assert (
            s.scalar(text("SELECT xmin::text FROM flight_surface_routes WHERE flight_id='a'"))
            == before
        )
        assert s.execute(
            text(
                "SELECT inference_reason, inference_method FROM flight_surface_routes "
                "WHERE flight_id='i'"
            )
        ).one() == ("od_unresolved", None)

    with db.session(write=True) as s:
        replace_results(s, report["graph"], [])
        assert not s.scalar(
            text("""
            SELECT count(*) FROM flight_surface_routes WHERE inference_computed_at IS NOT NULL
            OR inference_reason IS NOT NULL OR inference_metrics <> '{}'::jsonb
        """)
        )


def test_holdout(flight_database_factory, monkeypatch):
    from adsb_processing.surface_enrichment.inference import evaluation

    graph, db, airport, aprons = seed(
        flight_database_factory, monkeypatch, [str(i) for i in range(50)]
    )
    with db.session(write=True) as s:
        s.execute(
            text("""UPDATE flight_surface_profiles SET timing_evidence=jsonb_set(
            timing_evidence,'{runway_exit}',(timing_evidence->'runway_exit') ||
            jsonb_build_object('lower',runway_exit,'upper',runway_exit))""")
        )
    build_references(db, graph, airport, write=True, stand_aprons=aprons)
    assert evaluation.fold(7, 12) == evaluation.fold(12, 7)
    original = evaluation.FlightBank.predict
    anchors = evaluation.stand_anchors
    monkeypatch.setattr(
        evaluation,
        "stand_anchors",
        lambda g, geographic=False: {"S1": (116.579695, 40.102112)} if geographic else anchors(g),
    )

    def check(bank, row, fixes, metrics):
        assert (
            row.route is None
            and set(row.review) <= {"boundary_epoch", "block_epoch", "edge_fill", "block_fill"}
            and row.match.flight_pk not in bank.bank.ref
        )
        assert row.review["edge_fill"] and row.review["block_fill"]
        assert row.review["block_epoch"] - row.review["boundary_epoch"] == 100
        assert len(fixes) < 11
        assert all(evaluation.fold(pk, None) == "train" for pk in bank.bank.ref)
        return original(bank, row, fixes, metrics)

    monkeypatch.setattr(evaluation.FlightBank, "predict", check)
    with db.session() as s:
        report = evaluation.run(s, graph, aprons)
        for part in ("test", "validation"):
            assert report[part]["stats"]["all"]["total"]["coverage"] > 0
            assert report[part]["reasons"].total() == 4 * report["sizes"][part] > 0
        assert not s.scalar(
            text(
                "SELECT count(*) FROM public.flight_surface_routes"
                " WHERE inference_reason IS NOT NULL"
            )
        )


def test_weighted_exact_vote_and_gap():
    # newfit.fit computes gap before exact-route voting changes the selected donor.
    ref = {
        j: {5: stem, 6: route}
        for j, (stem, route) in enumerate([("A", "x"), ("A", "y"), ("A", "y"), ("B", "z")])
    }
    dists = [[d, 1.0, 1.0, 0.0, d] * 2 for d in (0.0, 1.0, 2.0, 40.0)]
    fit = july_fit(ref, list(ref), dists)
    assert (fit["main"], fit["full"], fit["j"], fit["gap"]) == ("A", "y", 1, 40)
    assert fit["pr"] == pytest.approx(0.6442, abs=0.0001)
    assert fit["n"] == 3 and fit["nc"] == 2
    tied = july_fit(ref, [3, 0], [dists[0], dists[0]])
    assert (tied["main"], tied["ratio"], tied["gap"]) == ("B", 0.5, 0)


def window():
    return dict(
        ps=[[i * 10, i * 100, 0, 22] for i in range(11)],
        rad=1000,
        s=(1000, 0),
        d=0,
        r=0,
        o1=0,
        o2=0,
        maxs=1000,
        tags=[],
        flags=[],
        bad=False,
        raw=11,
        alt=None,
        alln=11,
        conflict=None,
    )


def context():
    return dict(
        tow="未见换位",
        previous="仅参考路线",
        guard="",
        seconds=100,
        original_class="",
        original_route=None,
    )


@pytest.mark.parametrize(("offset", "eligible"), [(360, True), (360.01, False)])
def test_neighbour_gate_uses_slim_endpoint(offset, eligible):
    compared = []

    class RecordingIndex(DistanceIndex):
        def distances(self, target, keys):
            compared.extend(keys)
            return super().distances(target, keys)

    bank = Bank(prepare=prepare_track, index=RecordingIndex)
    donor = window()
    donor["ps"][-1][1] += offset
    # The last raw point is exactly 5 m away, so slim keeps the preceding point.
    donor["ps"].append([110, 1005 + offset, 0, 22])
    bank.add(1, ("进港", "A", "18R", "P"), "main", "ra", None, True, donor)
    bank.predict(2, ("进港", "B", "18R", "P"), window(), context())
    assert bool(compared) is eligible


def test_splice_before_neighbour_and_loop_protection():
    k = ("进港", "A", "18R", "P")
    key = ("进港", "B", "18R", "P")
    stem = (("0", "1", 0), ("1", "2", 0), ("2", "3", 0), ("3", "4", 0))
    a = Route(k, "main", "ra", "la", stem + (("4", "A", 0),), 4, True)
    b = Route(("进港", "B", "01", "P"), "other", "rb", "lb", stem + (("4", "B", 1),), 4, True)
    bank = Bank(prepare=prepare_track, index=DistanceIndex)
    for j in (1, 2):
        bank.add(j, k, "main", "ra", "la", True, window())
    bank.add(3, b.key, "other", "rb", "lb", True, window())
    assert bank.predict(10, key, window(), context())["source"] == "邻位轨迹推断"
    bank.splices = splice([a, b], Counter(ra=2, rb=1))
    result = bank.predict(10, key, window(), context())
    assert (result["source"], result["main"], result["link"], result["full"]) == (
        "接点与轨迹推断",
        "main",
        "lb",
        None,
    )
    loop = Route(b.key, "other", "rb", "lb", stem + (("4", "1", 0),), 4, True)
    assert key not in splice([a, loop], Counter(ra=2, rb=1))


def test_frequency_and_risk_order():
    k = ("离港", "A", "18R", "P")
    bank = Bank(prepare=prepare_track, index=DistanceIndex)
    none = dict(window(), ps=[], rad=0, d=None, r=None, raw=0, alln=0)
    for j in range(4):
        bank.add(j, k, "main", "ra", None, False, window())
    assert not bank.predict(10, k, none, context())["source"]
    bank.add(4, k, "other", "rb", None, False, window())
    result = bank.predict(10, k, none, context())
    assert (result["source"], result["pct"], result["full"]) == ("频次推断", 0.8, None)
    assert not bank.predict(10, k, dict(none, alln=1), context())["source"]
    assert not bank.predict(10, k, none, dict(context(), tow="信息不足"))["source"]
    conflict = dict(window(), tags=["多次越界", "时长异常"])
    assert bank.predict(10, k, conflict, context())["reason"] == "跑道或滑行时段存在分歧"
    assert (
        bank.predict(10, k, window(), dict(context(), guard="轨迹指向过站对侧机位"))["reason"]
        == "轨迹指向过站对侧机位"
    )
