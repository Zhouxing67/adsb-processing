"""Fixed PEK July cases. No dependency on historical files."""

from dataclasses import replace

import pytest

from pek_legacy.reference.admission import Sample, assess, ground
from pek_legacy.reference.branch import Exact, group
from pek_legacy.reference.review import ALLOWED, review

X, Y = 116.617599, 40.058914
TRACK = [(100 + i * 20, X - i * 0.002, Y, 18.0) for i in range(6)]
ANCHORS = {"501": TRACK[-1]}
SAMPLE = Sample(True, "501", "01", 100, 200, 200, 100, 0.8, 500, 900, (), True)


@pytest.mark.parametrize(
    "coverage,gap,tier",
    [(0.8, 500, "同位样本"), (0.8, 500.01, "覆盖或间隔未达标"), (0.15, 1600, "覆盖或间隔未达标")],
)
def test_first_round_is_not_a_veto(coverage, gap, tier):
    errors, metrics = assess(replace(SAMPLE, quality=coverage, maxgap=gap), TRACK, ANCHORS)
    assert not errors and metrics["first_round"] == tier and metrics["second_round"]


@pytest.mark.parametrize("tier", sorted(ALLOWED))
def test_route15_strict_limits(tier):
    assert review(tier, (), 180, 350, 10, 10, 45, 100, 100, 4045) == []
    assert review(
        tier,
        ("多次越界", "起降较原值偏移", "近远属性冲突", "时长异常"),
        180.01,
        350.01,
        10,
        10,
        45.01,
        99.99,
        100,
        4045.01,
    ) == [
        "起降较原值偏移",
        "时长异常",
        "多次越界",
        "近远属性冲突",
        "机位端偏离",
        "跑道端偏离",
        "点位跳变",
        "移动范围不足100米",
        "时长与路程不符",
    ]


def test_missing_anchor_sparse_and_departure():
    errors, m = assess(SAMPLE, TRACK, {})
    assert not errors and m["first_round"] == "无机位坐标"
    errors, m = assess(SAMPLE, TRACK[:-1], ANCHORS)
    assert not errors and m["first_round"] == "端点观测不足"
    dep = replace(SAMPLE, ar=False, ed=200, bl=100, same=False)
    errors, m = assess(dep, [(300 - t, x, y, v) for t, x, y, v in reversed(TRACK)], ANCHORS)
    assert not errors and m["first_round"] == "其他双端样本"
    assert assess(SAMPLE, TRACK[:4], ANCHORS)[0] == ["时窗内点不足"]
    assert assess(replace(SAMPLE, F=("定时轴线分歧",)), TRACK, ANCHORS)[0] == ["其他分歧"]


def test_full_track_and_clipped_motion():
    out = [(270 + i * 10, X + 0.002 * i, Y, 15.0) for i in range(3)]
    assert assess(replace(SAMPLE, end=290), TRACK + out, ANCHORS)[0] == ["轮挡附近待核"]
    assert not assess(replace(SAMPLE, end=270), TRACK + out, ANCHORS)[0]
    other = [(t, X, Y, 0.0) for t in (10, 40, 70)]
    assert assess(replace(SAMPLE, start=10), other + TRACK, dict(ANCHORS, other=other[0]))[0] == [
        "轮挡附近待核"
    ]
    local = [(t, X + 0.006 + i * 0.0003, Y, 15.0) for i, (t, *_) in enumerate(TRACK)]
    assert assess(SAMPLE, local, {"501": local[-1]})[0] == ["机坪局部观测"]


def test_ground_window():
    p = (70, X, Y, 0, 110.0)
    assert ground(
        [p, p, (69, X, Y, 0, 1.0), (90, X, Y, 1, 1.0), (100 + 36 * 3600, X, Y, 0, 0.0)], 100, 1
    ) == [p[:3] + (110.0,)]


def test_direction_apron_and_parallel_edges():
    edges = tuple((str(i), str(i + 1), 0) for i in range(1, 6))
    a = Exact("arrival", "01", "Apron Nr.1", "501", edges, 2)
    b = replace(a, stand="503", edges=edges[:-1] + (("5", "9", 0),), order=1)
    assert group([a, b]) == [([1, 0], 4)]
    for other in (
        replace(b, stand="501"),
        replace(b, runway="19"),
        replace(b, apron="Apron Nr.2"),
        replace(b, edges=(("1", "2", 1),) + b.edges[1:]),
    ):
        assert len(group([a, other])) == 2
    assert group([replace(p, movement="departure", edges=p.edges[::-1]) for p in (a, b)]) == [
        ([1, 0], 4)
    ]


def test_calibrated_brackets_and_group_fallback():
    from datetime import timedelta

    from flight_builders import DEFAULT_START_UTC as t

    from flight.reference_quality import TimingEvidence
    from surface_enrichment.reference.adapter import prepare_windows

    seed = TimingEvidence(
        1,
        "arrival",
        t,
        "A",
        "01",
        t,
        t + timedelta(seconds=60),
        t + timedelta(seconds=460),
        "track_observed",
        "wide_bracket",
        "lower",
        "upper",
        None,
    )
    rows = [
        replace(seed, pk=i, source="track_observed" if i < 15 else "model_estimated")
        for i in range(20)
    ]
    target = replace(
        seed, pk=21, stand="B", block=None, boundary=None, method=None, source="missing"
    )
    groups = {"A": "Apron Nr.1", "B": "Apron Nr.1"}
    assert prepare_windows(rows[:-1] + [target], groups)[21].edge_fill == "insufficient"
    w = prepare_windows(rows + [target], groups)[21]
    assert w.ed == int(t.timestamp()) + 60 and w.bl == int(t.timestamp()) + 460
    assert w.block_fill == "A/01/Apron Nr.1"
    assert target.block is None
    assert (
        prepare_windows(rows + [replace(target, event=t + timedelta(days=32))], groups)[21].ed
        is None
    )
    rows[0] = replace(seed, source="model_estimated", pk=0)
    assert prepare_windows(rows + [target], groups)[21].block_fill == "insufficient"


def test_retract_only_imputed_block():
    from pek_legacy.reference.windows import Window, complete

    seed = Window(1, "07", True, "01", "A", "P", 100, 100, 150, 600, True, True, None)
    pool = {i: replace(seed, pk=i) for i in range(15)}
    pool[20] = replace(seed, pk=20, bl=None, peer=21)
    pool[21] = Window(21, "07", False, "01", "A", "P", 900, 900, 840, 600, True, True, 20)
    complete(pool)
    assert pool[20].bl is None and pool[20].block_fill == "turnaround_conflict"
    assert pool[21].bl == 600


def test_pek_reference_build(flight_database_factory, monkeypatch):
    from reference_builders import seeded_references
    from sqlalchemy import text

    from route_library.reference import validate_builds
    from surface_enrichment.reference.build import build_references

    graph, db = seeded_references(flight_database_factory)
    airport = "北京首都"
    # Align synthetic observations with the historical 18R threshold.
    monkeypatch.setattr(
        "surface_enrichment.reference.catalog.stand_anchors",
        lambda graph, geographic: {"S1": (116.579695, 40.102112)},
    )
    with db.session(write=True) as s:
        for sql in [
            "UPDATE flights SET dst_name=:airport,actual_arr=start_time-interval '60 seconds'",
            "UPDATE flight_enrichments SET airport=:airport",
            "UPDATE flight_surface_timings SET airport=:airport",
            """UPDATE adsb_observations o SET longitude=116.569695+
             extract(epoch FROM ts-f.start_time)*0.0001,latitude=40.102112,
             altitude=0,groundspeed=10,deleted=true FROM flights f WHERE o.flight_pk=f.flight_pk""",
            """UPDATE flight_match_results SET coverage_ratio=null,max_gap_m=800,
             route_id=CASE WHEN flight_id='d' THEN NULL ELSE route_id END""",
            """UPDATE flight_surface_timings t SET evidence_json=jsonb_set(evidence_json,
             '{reasons}','["multiple_crossings"]') FROM flights f
             WHERE t.flight_pk=f.flight_pk AND f.flight_id='a'""",
        ]:
            s.execute(text(sql), {"airport": airport})

    def run(write=False):
        return build_references(db, graph, airport, write=write, stand_aprons={"S1": "Apron Nr.1"})

    first = run()
    assert first["totals"]["pek_admitted"] == 3, first
    assert first["totals"]["admitted"] == 2
    assert first["totals"]["reused_binding"] == 1
    assert first["totals"]["多次越界"] == 1
    assert run(True) == first
    with db.session(write=True) as s:
        validate_builds(s)
        assert s.scalar(text("SELECT reference_count FROM route_decompositions")) == 2
        assert s.scalar(text("SELECT apron_group FROM route_stems")) == "Apron Nr.1"
        assert (
            s.scalar(text("SELECT route_id FROM flight_match_results WHERE flight_id='d'")) is None
        )
        s.execute(text("UPDATE route_library SET status='rejected'"))
        assert not s.scalar(text("SELECT count(*) FROM route_decompositions"))
    report = run()
    assert report["totals"]["pek_admitted"] == 3
    assert report["totals"]["admitted"] == 0
    with db.session(write=True) as s:
        s.execute(text("UPDATE flight_match_results SET route_id=NULL"))
    rejected = run()["totals"]
    assert rejected["admitted"] == 0 and rejected["route_not_passed"] == 4
    assert not rejected["pending_import"]
    with db.session(write=True) as s:
        s.execute(text("UPDATE route_library SET status='verified'"))
    reused = run(True)["totals"]
    assert reused["admitted"] == 2 and reused["reused_binding"] == 4
    with db.session(write=True) as s:
        validate_builds(s)
        assert s.scalar(text("SELECT count(route_id) FROM flight_match_results")) == 0
        assert s.scalar(text("SELECT reference_count FROM route_decompositions")) == 2
        s.execute(text("UPDATE route_library SET anomaly_status='anomalous'"))
        assert not s.scalar(text("SELECT count(*) FROM current_reference_graphs"))
        validate_builds(s)
        assert not s.scalar(text("SELECT count(*) FROM current_reference_graphs"))
    assert run()["totals"]["admitted"] == 0
    with db.session(write=True) as s:
        s.execute(text("UPDATE route_library SET anomaly_status='passed',stand_ref='S2'"))
    assert run(True)["totals"]["pending_import"] == 3
    with db.session(write=True) as s:
        validate_builds(s)
        assert s.scalar(text("SELECT count(*) FROM current_reference_graphs")) == 1
        s.execute(text("UPDATE route_library SET stand_ref='S1'"))
        assert not s.scalar(text("SELECT count(*) FROM current_reference_graphs"))
        validate_builds(s)
        assert not s.scalar(text("SELECT count(*) FROM current_reference_graphs"))

    with db.session(write=True) as s:
        s.execute(
            text("""INSERT INTO route_library
            (route_id,graph_id,movement,stand_ref,runway_ref,runway_interface_node,
             edges_json,edge_count,total_length_m,anomaly_status)
            SELECT 'duplicate',graph_id,movement,stand_ref,runway_ref,runway_interface_node,
                   edges_json,edge_count,total_length_m,anomaly_status FROM route_library""")
        )
    with pytest.raises(ValueError, match="duplicate.*route"):
        run(True)
    with db.session(write=True) as s:
        s.execute(text("DELETE FROM route_library WHERE route_id='duplicate'"))
        s.execute(text("DELETE FROM flight_match_results WHERE flight_id='c'"))
        from route_library.models import make_route_id

        graph_key, edges = s.execute(text("SELECT graph_id,edges_json FROM route_library")).one()
        canonical = make_route_id(graph_key, "arrival", "S1", "18R", edges)
        s.execute(text("UPDATE route_library SET route_id=:id"), {"id": canonical})
    assert run(True)["totals"]["admitted"] == 2
    with db.session() as s:
        assert s.scalar(text("SELECT route_id FROM route_decompositions")) == canonical
        assert not s.scalar(text("SELECT count(route_id) FROM flight_match_results"))
    with db.session(write=True) as s:
        validate_builds(s)
        assert s.scalar(text("SELECT count(*) FROM current_reference_graphs")) == 1
        s.execute(
            text("""UPDATE flight_surface_timings SET aibt=NULL WHERE flight_pk IN
                         (SELECT flight_pk FROM flights WHERE flight_id='c')""")
        )
        assert not s.scalar(text("SELECT count(*) FROM current_reference_graphs"))
        validate_builds(s)
        assert not s.scalar(text("SELECT count(*) FROM current_reference_graphs"))


def test_grouping_and_cross_runway_links():
    from collections import Counter

    from test_path_decomposition import _GraphBuilder

    from path_map.decomposition import DecompositionConfig, DecompositionInput
    from path_map.path import Path
    from route_library.reference import split_references
    from surface_enrichment.reference.adapter import apron, decompose

    assert apron("W105", {}) == "Apron W1"
    assert apron("M12", {}) == "Apron M"
    assert apron("N21", {"N21": "Gate"}) == "Gate"
    assert apron("401", {}) != apron("402", {})
    b = _GraphBuilder()
    chains = [(r, s, [r, "a", "b", "c", "d", s]) for r in ("01", "19") for s in ("501", "502")]
    for _, _, chain in chains:
        b.add_chain(chain)
    graph = b.build()
    routes = {
        r + s: DecompositionInput(r + s, "arrival", r, s, Path(graph, b.directed_edges(chain)), "P")
        for r, s, chain in chains
    }
    cfg = DecompositionConfig()
    counts = Counter(dict.fromkeys(routes, 3))
    parts = split_references(
        "g", routes, counts, cfg, parts=decompose(list(routes.values()), cfg), share_links=True
    )
    assert len(parts.stems) == len(parts.links) == 2
    assert {link["runway"] for link in parts.links} == {"*"}
    assert sum(row["n"] for row in parts.mappings) == 12
