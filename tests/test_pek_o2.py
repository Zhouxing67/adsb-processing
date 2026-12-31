"""Fixed PEK v3_eval / v3raw / v3export and V4 assign cases."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import networkx as nx
import pytest
from flight_builders import make_flight
from pyproj import Proj
from shapely.geometry import LineString
from sqlalchemy import text

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.timing.models import TimeFlight
from adsb_processing.flight.turnaround import Event, screen_turnarounds
from adsb_processing.flight.turnaround.refresh import refresh_turnarounds
from adsb_processing.flight.turnaround.stops import StopConfig
from adsb_processing.pek_legacy.stand_change import End, StandIndex, decide, dwell_minutes
from adsb_processing.surface_enrichment.timing.batch import surface_batch
from adsb_processing.surface_enrichment.turnaround.adapter import StandChanges
from adsb_processing.surface_enrichment.turnaround.batch import save_screening
from adsb_processing.surface_enrichment.turnaround.screening import preview_turnarounds

A = End("501", True, "reported", 1000, 3.704, 15, True, False, 1, "")
D = replace(A, stand="503", epoch=2000)


@pytest.mark.parametrize(
    "a,d,sep,dwell,grade",
    [
        (A, D, 100, 5, "高"),
        (A, D, 100, 1440, "高"),
        (A, D, 100, 1440.01, None),
        (A, D, 100, 4.99, None),
        (A, D, 100, None, None),
        (A, D, 99, 5, "中"),
        (A, D, 99.96, 5, "高"),
        (replace(A, radius=15.004), D, 100, 5, "高"),
        (replace(A, radius=15.006), D, 100, 5, "中"),
        (replace(A, radius=20), D, 100, 5, "中"),
        (replace(A, radius=20.001), D, 100, 5, None),
        (replace(A, original=False, source="backfill"), D, 99, 5, None),
        (replace(A, source="manual"), D, 100, 5, "中"),
        (replace(A, zeros=0, source="backfill", original=False), D, 100, 5, "低"),
        (replace(A, zeros=0), D, 100, 5, "中"),
        (replace(A, zeros=0), D, 99, 5, None),
        (replace(A, kmh=3.705), D, 100, 5, None),
        (replace(A, connected=False), D, 100, 5, None),
        (replace(A, jump=True), D, 100, 5, None),
        (A, replace(D, epoch=1000), 100, 5, None),
        (A, replace(D, stand="501"), 100, 5, None),
    ],
)
def test_decisions(a, d, sep, dwell, grade):
    assert decide(a, d, sep, dwell, both_primary=True, shared_track=False)[1] == grade


def test_usage_and_clock():
    assert decide(A, D, 100, 5, both_primary=False, shared_track=False)[1] is None
    assert decide(A, D, 100, 5, both_primary=True, shared_track=True)[1] is None
    assert dwell_minutes(100.9, 400.1) == 5
    assert dwell_minutes(100.1, 399.99) == 4.98


def test_clusters():
    index = StandIndex({"501": (116.60, 40.08), "503": (116.603, 40.08)})
    seq = [
        (t, lon, 40.08, 0.0, speed)
        for t, lon, speed in [
            (100, 116.603, 0),
            (110, 116.603, 0),
            (200, 116.60, 0),
            (275, 116.60, 0),
            (370, 116.602, 10),
            (390, 116.60, 0),
            (410, 116.60, 0),
            (410, 116.60, 1),
        ]
    ]
    e = index.observe(seq, 0, True, "501", True, "reported")
    assert e and e.epoch == 390 and e.near and e.zeros == 2 and e.alternate == "503"
    assert decide(e, D, 256, 5, both_primary=True, shared_track=False)[1] == "高"


def test_raw_deleted_stops_and_revisions(monkeypatch):
    start = datetime(2024, 7, 1, tzinfo=UTC)

    def at(t):
        return start + timedelta(seconds=t)

    anchors = {"501": (116.60, 40.08), "503": (116.603, 40.08)}
    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.turnaround.adapter.stand_anchors",
        lambda graph, geographic: anchors,
    )
    a = Event(1, "ABC", "arrival", start, "501")
    d = Event(2, "ABC", "departure", at(3600), "503")
    pairs = screen_turnarounds([a, d], anchors, shared={}).pairs
    flights = {
        1: TimeFlight(
            a, "07", None, False, stand_revision={"source": "backfill", "original_value": None}
        ),
        2: TimeFlight(d, "07", None, False),
    }
    batch = StandChanges(None, flights, pairs, set())

    def point(t, lon, speed=0):
        return TimedFix(at(t), lon, 40.08, speed, 0, True)

    batch.observe(
        flights[1],
        [point(100, 116.603), point(110, 116.603), point(200, 116.602, 9), point(220, 116.60)],
    )
    batch.observe(flights[2], [point(3000, 116.603), point(3020, 116.601, 9)])
    result = batch.evaluate(a, d, at(220), at(3020))
    assert result["confidence"] == "medium" and result["alternate_stop"]
    assert not result["arrival"]["original"] and result["arrival"]["alternate"] == "503"
    assert result["reason"] == "推断初停机位和两端低速位置"


def test_pek_timing_and_rescreen(flight_database_factory, monkeypatch):
    from adsb_processing.flight.timing.models import EventEstimate
    from adsb_processing.surface_enrichment.timing import batch

    # Stand-only graph. Supply independent runway observations for final chronology.
    extract = batch.extract

    def with_edge(f, *args, **kwargs):
        result = extract(f, *args, **kwargs)
        t = at(60 if f.event.movement == "arrival" else 3540)
        result.edge = EventEstimate(t, "crossing", "track_observed", "medium", None, None)
        return result

    monkeypatch.setattr(batch, "extract", with_edge)
    airport = "北京首都"
    start = datetime(2024, 7, 1, tzinfo=UTC)

    def at(sec):
        return start + timedelta(seconds=sec)

    network = nx.MultiGraph()
    pts = [(116.60, 40.08), (116.6015, 40.08), (116.603, 40.08)]
    for i, pos in enumerate(pts, 1):
        network.add_node(str(i), pos=pos)
    for i, stand in enumerate(("501", "503")):
        network.add_edge(
            str(i + 1),
            str(i + 2),
            aeroway="parking_position",
            ref=stand,
            geometry=LineString(pts[i : i + 2]),
        )
    graph = AirportGraph(network, Proj("EPSG:32650"))

    def metadata(seq):
        return [dict(groundspeed=v, altitude=0) for v in seq]

    arr = make_flight(
        "a",
        [pts[1], pts[0], pts[0]],
        movement="arrival",
        stand="501",
        a_num="AA",
        actual_arr=start,
        dst_name=airport,
        start_time=at(300),
        observation_metadata=metadata([8, 0, 0]),
    )
    dep = make_flight(
        "b",
        [pts[2], pts[2], pts[1]],
        movement="departure",
        stand="503",
        a_num="AA",
        actual_dep=at(3600),
        org_name=airport,
        start_time=at(2800),
        observation_metadata=metadata([0, 0, 8]),
    )
    db = flight_database_factory([arr, dep]).postgres

    def screen():
        preview = preview_turnarounds(db, graph, airport, stop_config=StopConfig())
        save_screening(db, graph, preview)

    def run(**kwargs):
        return surface_batch(db, graph, airport, half_widths={}, **kwargs)

    def read():
        with db.session() as s:
            return s.execute(
                text("SELECT tow_status,tow_confidence,dwell_min FROM flight_turnarounds")
            ).one()

    screen()
    assert read()[1] is None
    assert run()["stand_change/high"] == 1
    assert read()[1] is None
    standalone = run(write=True)
    assert read()[:2] == ("suspected_tow", "high")
    expected_pair = read()
    with db.session(write=True) as s:
        dep_pk = s.scalar(
            text("UPDATE flight_turnarounds SET dwell_min=NULL RETURNING departure_flight_pk")
        )
        identity = s.scalar(text("SELECT timing_graph_id FROM flight_surface_profiles LIMIT 1"))
        refresh_turnarounds(s, airport, identity, {dep_pk})
    assert read() == expected_pair
    with monkeypatch.context() as patch:
        patch.setattr(batch, "shared_tracks", lambda *_: pytest.fail("second overlap scan"))
        patch.setattr(batch, "previous_peers", lambda *_: pytest.fail("full build peer lookup"))
        assert run(write=True, screen_first=True) == standalone
        assert read() == expected_pair
    with pytest.raises(ValueError, match="full write"):
        run(screen_first=True)
    with pytest.raises(ValueError, match="full write"):
        run(screen_first=True, write=True, keys={1})
    screen()
    assert read()[:2] == ("suspected_tow", "high") and read()[2] is not None
    with db.session(write=True) as s:
        pk = s.scalar(
            text(
                "UPDATE flights SET updated_at=now(), od_review=jsonb_build_object("
                "'stand',jsonb_build_object('original_value','502','source','manual')) "
                "WHERE movement='arrival' RETURNING flight_pk"
            )
        )
    screen()
    assert read()[1] is None
    run(write=True, keys={pk})
    assert read()[1] == "medium"
    with db.session() as s:
        assert (
            s.scalar(
                text(
                    "SELECT timing_evidence->'stand_change'->>'stand_change' "
                    "FROM flight_surface_profiles WHERE movement='arrival'"
                )
            )
            == "503"
        )
        assert (
            s.scalar(
                text(
                    "SELECT timing_evidence->'stand_change' "
                    "FROM flight_surface_profiles WHERE movement='departure'"
                )
            )
            is None
        )


def _pek_two_stand_graph() -> tuple[AirportGraph, list[tuple[float, float]]]:
    network = nx.MultiGraph()
    pts = [(116.60, 40.08), (116.6015, 40.08), (116.603, 40.08)]
    for i, pos in enumerate(pts, 1):
        network.add_node(str(i), pos=pos)
    for i, stand in enumerate(("501", "503")):
        network.add_edge(
            str(i + 1),
            str(i + 2),
            aeroway="parking_position",
            ref=stand,
            geometry=LineString(pts[i : i + 2]),
        )
    return AirportGraph(network, Proj("EPSG:32650")), pts


def _patch_stand_only_edges(monkeypatch: pytest.MonkeyPatch) -> None:
    from adsb_processing.flight.timing.models import EventEstimate
    from adsb_processing.surface_enrichment.timing import batch

    original_extract = batch.extract

    def with_edge(f, *args, **kwargs):
        result = original_extract(f, *args, **kwargs)
        assert f.event.time is not None
        delta = timedelta(seconds=60 if f.event.movement == "arrival" else -60)
        result.edge = EventEstimate(
            f.event.time + delta, "crossing", "track_observed", "medium", None, None
        )
        return result

    monkeypatch.setattr(batch, "extract", with_edge)


def test_pek_repair_and_scoped_matches_full_recompute(flight_database_factory, monkeypatch):
    """Scenario 1: re-pairing A from B to C clears old O2 state; scoped write == full write."""
    _patch_stand_only_edges(monkeypatch)
    airport = "北京首都"
    start = datetime(2024, 7, 1, tzinfo=UTC)
    graph, pts = _pek_two_stand_graph()

    def at(sec: int) -> datetime:
        return start + timedelta(seconds=sec)

    def metadata(seq: list[int]) -> list[dict[str, int]]:
        return [dict(groundspeed=v, altitude=0) for v in seq]

    def build_after_repair():
        arr = make_flight(
            "a",
            [pts[1], pts[0], pts[0]],
            movement="arrival",
            stand="501",
            a_num="AA",
            actual_arr=start,
            dst_name=airport,
            start_time=at(300),
            observation_metadata=metadata([8, 0, 0]),
        )
        dep_b = make_flight(
            "b",
            [pts[2], pts[2], pts[1]],
            movement="departure",
            stand="503",
            a_num="AA",
            actual_dep=at(3600),
            org_name=airport,
            start_time=at(2800),
            observation_metadata=metadata([0, 0, 8]),
        )
        dep_c = make_flight(
            "c",
            [pts[2], pts[2], pts[1]],
            movement="departure",
            stand="503",
            a_num="CC",
            actual_dep=at(4200),
            org_name=airport,
            start_time=at(3400),
            observation_metadata=metadata([0, 0, 8]),
        )
        db = flight_database_factory([arr, dep_b, dep_c]).postgres
        preview = preview_turnarounds(db, graph, airport, stop_config=StopConfig())
        save_screening(db, graph, preview)
        surface_batch(db, graph, airport, half_widths={}, write=True)

        with db.session() as s:
            pks = dict(s.execute(text("SELECT flight_id, flight_pk FROM flights")).all())
            initial = s.execute(
                text(
                    "SELECT arrival_flight_pk, departure_flight_pk, "
                    "dwell_min, tow_status, tow_confidence, reason "
                    "FROM flight_turnarounds"
                )
            ).all()
        assert len(initial) == 1
        assert initial[0][:2] == (pks["a"], pks["b"])
        assert initial[0][2] is not None
        assert initial[0][3:5] == ("suspected_tow", "high")
        assert initial[0][5].startswith("o2/")

        # Reassign registration so A pairs with C and B becomes unpaired.
        with db.session(write=True) as s:
            s.execute(
                text(
                    "UPDATE flights SET a_num='BB', updated_at=updated_at + interval '1 second' "
                    "WHERE flight_id='b'"
                )
            )
            s.execute(
                text(
                    "UPDATE flights SET a_num='AA', updated_at=updated_at + interval '1 second' "
                    "WHERE flight_id='c'"
                )
            )

        rescreened = preview_turnarounds(db, graph, airport, stop_config=StopConfig())
        save_screening(db, graph, rescreened)
        return db, pks

    def snapshot(db):
        with db.session() as s:
            id_by_pk = dict(s.execute(text("SELECT flight_pk, flight_id FROM flights")).all())
            profiles = {}
            for row in s.execute(
                text("""
                    SELECT flight_pk, aldt, runway_exit, aibt, aobt, runway_entry, atot,
                           runway_occupancy_s, taxi_in_s, taxi_out_s, surface_taxi_s,
                           block_source_tier, sample_tier, uses_post_hoc_track,
                           uses_paired_turnaround, timing_evidence
                    FROM flight_surface_profiles
                """)
            ).mappings():
                ev = dict(row["timing_evidence"])
                if ev.get("peer") is not None:
                    ev["peer"] = id_by_pk[int(ev["peer"])]
                profiles[id_by_pk[row["flight_pk"]]] = (
                    row["aldt"],
                    row["runway_exit"],
                    row["aibt"],
                    row["aobt"],
                    row["runway_entry"],
                    row["atot"],
                    row["runway_occupancy_s"],
                    row["taxi_in_s"],
                    row["taxi_out_s"],
                    row["surface_taxi_s"],
                    row["block_source_tier"],
                    row["sample_tier"],
                    row["uses_post_hoc_track"],
                    row["uses_paired_turnaround"],
                    ev,
                )
            turnarounds = {
                (id_by_pk[r[0]], id_by_pk[r[1]]): tuple(r[2:])
                for r in s.execute(
                    text(
                        "SELECT arrival_flight_pk, departure_flight_pk, "
                        "dwell_min, tow_status, tow_confidence, reason "
                        "FROM flight_turnarounds"
                    )
                ).all()
            }
        return profiles, turnarounds

    # 1. Verify rescreen alone drops A-B and creates fresh A-C without inheriting old O2 state.
    db_scoped, pks_scoped = build_after_repair()
    with db_scoped.session() as s:
        after_screen = s.execute(
            text(
                "SELECT arrival_flight_pk, departure_flight_pk, "
                "dwell_min, tow_status, tow_confidence, reason "
                "FROM flight_turnarounds"
            )
        ).all()
    assert after_screen == [
        (pks_scoped["a"], pks_scoped["c"], None, "mismatch_unconfirmed", None, "awaiting_timing")
    ]

    # 2. Scoped timing write specifying only A must expand to A, B, and C.
    scoped_counts = surface_batch(
        db_scoped, graph, airport, half_widths={}, write=True, keys={pks_scoped["a"]}
    )
    assert scoped_counts["total"] == 3
    scoped_profiles, scoped_turnarounds = snapshot(db_scoped)
    assert scoped_profiles["a"][-1]["peer"] == "c"
    assert scoped_profiles["c"][-1]["peer"] == "a"
    assert scoped_profiles["b"][-1]["peer"] is None
    assert scoped_profiles["b"][-2] is False  # uses_paired_turnaround
    assert set(scoped_turnarounds) == {("a", "c")}
    assert scoped_turnarounds[("a", "c")][1:3] == ("suspected_tow", "high")
    assert scoped_turnarounds[("a", "c")][0] is not None
    assert scoped_turnarounds[("a", "c")][3].startswith("o2/")

    # 3. Full timing write from the same post-rescreen state must match field-by-field.
    db_full, _ = build_after_repair()
    full_counts = surface_batch(db_full, graph, airport, half_widths={}, write=True)
    assert full_counts["total"] == 3
    full_profiles, full_turnarounds = snapshot(db_full)
    assert scoped_profiles == full_profiles
    assert scoped_turnarounds == full_turnarounds


@pytest.mark.parametrize("clear_col,clear_movement", [("aibt", "arrival"), ("aobt", "departure")])
def test_pek_refresh_distinguishes_graph_mismatch_from_missing_block(
    flight_database_factory, monkeypatch, clear_col, clear_movement
):
    """Scenario 2: graph mismatch clears O2 state; missing block clears only dwell_min."""
    _patch_stand_only_edges(monkeypatch)
    airport = "北京首都"
    start = datetime(2024, 7, 1, tzinfo=UTC)
    graph, pts = _pek_two_stand_graph()

    def at(sec: int) -> datetime:
        return start + timedelta(seconds=sec)

    def metadata(seq: list[int]) -> list[dict[str, int]]:
        return [dict(groundspeed=v, altitude=0) for v in seq]

    def seed_valid_pair():
        arr = make_flight(
            "a",
            [pts[1], pts[0], pts[0]],
            movement="arrival",
            stand="501",
            a_num="AA",
            actual_arr=start,
            dst_name=airport,
            start_time=at(300),
            observation_metadata=metadata([8, 0, 0]),
        )
        dep = make_flight(
            "b",
            [pts[2], pts[2], pts[1]],
            movement="departure",
            stand="503",
            a_num="AA",
            actual_dep=at(3600),
            org_name=airport,
            start_time=at(2800),
            observation_metadata=metadata([0, 0, 8]),
        )
        db = flight_database_factory([arr, dep]).postgres
        preview = preview_turnarounds(db, graph, airport, stop_config=StopConfig())
        save_screening(db, graph, preview)
        surface_batch(db, graph, airport, half_widths={}, write=True)
        with db.session() as s:
            pks = dict(s.execute(text("SELECT movement, flight_pk FROM flights")).all())
            identity = s.scalar(text("SELECT timing_graph_id FROM flight_surface_profiles LIMIT 1"))
            before = s.execute(
                text(
                    "SELECT dwell_min, tow_status, tow_confidence, reason "
                    "FROM flight_turnarounds"
                )
            ).one()
        assert before[0] is not None
        assert before[1:3] == ("suspected_tow", "high")
        assert before[3].startswith("o2/")
        return db, pks, identity, before

    # 2a. Graph mismatch on one side invalidates O2 decision and dwell_min.
    db_graph, pks_g, identity_g, _ = seed_valid_pair()
    with db_graph.session(write=True) as s:
        s.execute(
            text(
                "UPDATE flight_surface_profiles SET timing_graph_id='stale-graph' "
                "WHERE flight_pk=:pk"
            ),
            {"pk": pks_g["departure"]},
        )
        refresh_turnarounds(s, airport, identity_g, set(pks_g.values()))
    with db_graph.session() as s:
        after_graph = s.execute(
            text("SELECT dwell_min, tow_status, tow_confidence, reason FROM flight_turnarounds")
        ).one()
    assert after_graph == (None, "mismatch_unconfirmed", None, "awaiting_timing")

    # 2b. Missing aibt/aobt only clears dwell_min while preserving valid O2 verdict.
    db_block, pks_b, identity_b, before_b = seed_valid_pair()
    with db_block.session(write=True) as s:
        s.execute(
            text(f"UPDATE flight_surface_profiles SET {clear_col}=NULL WHERE flight_pk=:pk"),
            {"pk": pks_b[clear_movement]},
        )
        refresh_turnarounds(s, airport, identity_b, set(pks_b.values()))
    with db_block.session() as s:
        after_block = s.execute(
            text("SELECT dwell_min, tow_status, tow_confidence, reason FROM flight_turnarounds")
        ).one()
    assert after_block == (None, before_b[1], before_b[2], before_b[3])
