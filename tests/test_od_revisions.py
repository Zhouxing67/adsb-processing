"""PostgreSQL regression tests for OD label revision tracking and original-value preservation."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import networkx as nx
import psycopg
import pytest
from flight_builders import make_flight
from flight_database_fixture import create_flight_database
from flight_database_fixture import test_database_dsn as _get_test_dsn
from pyproj import Proj
from shapely.geometry import LineString

from airport_surface import AirportGraph, graph_id
from airport_workbench.flights import FlightWorkbench
from flight.database import database_flight_key
from flight.match_results import FlightMatchResultRecord, FlightMatchResultRepository
from flight.od_backfill import ODBackfill


def _graph() -> AirportGraph:
    graph = nx.MultiGraph()
    coords = {
        "1": (116.5800, 40.0700),
        "2": (116.5810, 40.0700),
        "3": (116.5820, 40.0700),
        "4": (116.5830, 40.0700),
        "5": (116.5820, 40.0715),
        "6": (116.5830, 40.0715),
    }
    for node_id, pos in coords.items():
        graph.add_node(node_id, pos=pos)
    for u, v, aeroway, ref in (
        ("1", "2", "parking_position", "009"),
        ("2", "3", "taxiway", "T1"),
        ("3", "4", "runway", "01/19"),
        ("5", "6", "runway", "18L/36R"),
    ):
        graph.add_edge(
            u,
            v,
            key=0,
            geometry=LineString([coords[u], coords[v]]),
            first=u,
            last=v,
            source_type="manual",
            aeroway=aeroway,
            ref=ref,
        )
    return AirportGraph(graph, Proj("EPSG:32650"))


def _psycopg_dsn() -> str:
    dsn = _get_test_dsn()
    return (
        "postgresql://" + dsn.removeprefix("postgresql+psycopg://")
        if dsn.startswith("postgresql+psycopg://")
        else dsn
    )


def _fetch_flight(movement: str, flight_id: str) -> dict[str, Any]:
    with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT stand, stand_count, stand_updated_at, org_runway, dst_runway,
                   conflict_fields, od_review, updated_at
            FROM public.flights
            WHERE movement = %s AND flight_id = %s
            """,
            (movement, flight_id),
        )
        row = cur.fetchone()
    assert row is not None
    return {
        "stand": row[0],
        "stand_count": row[1],
        "stand_updated_at": row[2],
        "org_runway": row[3],
        "dst_runway": row[4],
        "conflict_fields": row[5],
        "od_review": row[6],
        "updated_at": row[7],
    }


def _seed_match(
    db,
    gid: str,
    movement: str,
    flight_id: str,
    *,
    stand_ref: str | None,
    runway_ref: str | None,
    decoded_stand: str | None,
    decoded_runway: str | None,
    decoded_runways: list[str] | None = None,
    phase1_result: str = "label_conflict",
    stage: str = "od_bounded",
    conflicts: list[str] | None = None,
) -> None:
    db.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=gid,
                movement=movement,
                flight_id=flight_id,
                status="success",
                stand_ref=stand_ref,
                runway_ref=runway_ref,
                edges_json='[["1","2",0],["2","3",0]]',
                edge_count=2,
                total_length_m=100.0,
                observation_count=2,
                elapsed_seconds=0.1,
                diagnostics={
                    "phase1_result": phase1_result,
                    "stage": stage,
                    "movement": movement,
                    "conflicts": conflicts or [],
                    "decoded_od": {
                        "stand": decoded_stand,
                        "runway": decoded_runway,
                        "runways": (
                            decoded_runways
                            if decoded_runways is not None
                            else ([decoded_runway] if decoded_runway else [])
                        ),
                    },
                },
            )
        ]
    )


def test_consecutive_manual_and_backfill_revisions_restore_clear_and_field_independence() -> None:
    airport_graph = _graph()
    gid = graph_id(airport_graph)
    dep = make_flight(
        "dep-chain",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position="010",
        org_runway="18L",
    )
    db = create_flight_database([dep], ["departure"])
    dep_key = database_flight_key("departure", "dep-chain")
    wb = FlightWorkbench(airport_graph, flight_database=db)
    try:
        # 1. Backfill runway: 18L -> 01 (first revision)
        _seed_match(
            db,
            gid,
            "departure",
            "dep-chain",
            stand_ref="009",
            runway_ref="01",
            decoded_stand="009",
            decoded_runway="01",
            phase1_result="label_conflict",
            stage="od_bounded",
            conflicts=["stand", "runway"],
        )
        snaps = {s.flight_key: s for s in wb.od.preview([dep_key])}
        out = wb.backfill({dep_key: snaps[dep_key].token}, "runway")
        assert (out.updated, out.preserved, out.invalidated) == (1, 0, 1)

        row = _fetch_flight("departure", "dep-chain")
        assert row["org_runway"] == "01"
        assert row["stand"] == "010"
        assert "stand" not in row["od_review"]
        assert row["od_review"]["runway"]["original_value"] == "18L"
        assert row["od_review"]["runway"]["previous_value"] == "18L"
        assert row["od_review"]["runway"]["source"] == "backfill"
        t1 = datetime.fromisoformat(row["od_review"]["runway"]["updated_at"])
        assert t1.tzinfo is not None

        # 2. Manual runway edit: 01 -> 19 -> 36R -> restore 18L -> manual clear None
        wb.update_runway(dep_key, "19")
        r2 = _fetch_flight("departure", "dep-chain")["od_review"]["runway"]
        assert r2["original_value"] == "18L"
        assert r2["previous_value"] == "01"
        assert r2["source"] == "manual"

        wb.update_runway(dep_key, "36R")
        r3 = _fetch_flight("departure", "dep-chain")["od_review"]["runway"]
        assert r3["original_value"] == "18L"
        assert r3["previous_value"] == "19"
        assert r3["source"] == "manual"

        # Restoring original value still retains revision history
        wb.update_runway(dep_key, "18L")
        r4 = _fetch_flight("departure", "dep-chain")["od_review"]["runway"]
        assert _fetch_flight("departure", "dep-chain")["org_runway"] == "18L"
        assert r4["original_value"] == "18L"
        assert r4["previous_value"] == "36R"
        assert r4["source"] == "manual"

        # Manual clear records change from 18L -> None
        wb.update_runway(dep_key, None)
        r5 = _fetch_flight("departure", "dep-chain")["od_review"]["runway"]
        assert _fetch_flight("departure", "dep-chain")["org_runway"] is None
        assert r5["original_value"] == "18L"
        assert r5["previous_value"] == "18L"
        assert r5["source"] == "manual"

        # 3. Editing stand does not overwrite runway revision; alternating manual + backfill
        wb.update_stand(dep_key, "009")
        row_s1 = _fetch_flight("departure", "dep-chain")
        assert row_s1["od_review"]["runway"] == r5
        assert row_s1["od_review"]["stand"]["original_value"] == "010"
        assert row_s1["od_review"]["stand"]["previous_value"] == "010"
        assert row_s1["od_review"]["stand"]["source"] == "manual"

        # Re-match after revision does not lose od_review
        _seed_match(
            db,
            gid,
            "departure",
            "dep-chain",
            stand_ref="009",
            runway_ref="01/19",
            decoded_stand="009",
            decoded_runway="01",
            decoded_runways=["01", "19"],
            phase1_result="accepted",
            stage="trajectory",
            conflicts=[],
        )
        rematched = _fetch_flight("departure", "dep-chain")
        assert rematched["od_review"]["stand"]["original_value"] == "010"

        # Backfill both: stand is already 009 (no-op for stand), runway None -> 01 (preserved!)
        snaps2 = {s.flight_key: s for s in wb.od.preview([dep_key])}
        out2 = wb.backfill({dep_key: snaps2[dep_key].token}, "both")
        assert (out2.updated, out2.preserved, out2.invalidated) == (1, 1, 0)
        row_after_both = _fetch_flight("departure", "dep-chain")
        # Stand was unchanged -> stand revision timestamp and source stay identical
        assert row_after_both["od_review"]["stand"] == row_s1["od_review"]["stand"]
        # Runway updated from None -> 01 with source=backfill, original_value still 18L
        assert row_after_both["od_review"]["runway"]["original_value"] == "18L"
        assert row_after_both["od_review"]["runway"]["previous_value"] is None
        assert row_after_both["od_review"]["runway"]["source"] == "backfill"
        # Match result preserved
        assert dep_key in db.match_results.get_by_keys(gid, [dep_key])
    finally:
        wb.close()
        db.close()


def test_original_null_stays_null_across_multiple_revisions() -> None:
    airport_graph = _graph()
    gid = graph_id(airport_graph)
    dep = make_flight(
        "dep-null",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position=None,
        org_runway=None,
    )
    db = create_flight_database([dep], ["departure"])
    dep_key = database_flight_key("departure", "dep-null")
    wb = FlightWorkbench(airport_graph, flight_database=db)
    try:
        _seed_match(
            db,
            gid,
            "departure",
            "dep-null",
            stand_ref="009",
            runway_ref="01/19",
            decoded_stand="009",
            decoded_runway="01",
            decoded_runways=["01", "19"],
            phase1_result="accepted",
            stage="trajectory",
        )
        snap = wb.od.preview([dep_key])[0]
        out = wb.backfill({dep_key: snap.token}, "both")
        assert (out.updated, out.preserved, out.invalidated) == (1, 1, 0)

        first = _fetch_flight("departure", "dep-null")["od_review"]
        assert first["stand"]["original_value"] is None
        assert first["stand"]["previous_value"] is None
        assert first["stand"]["source"] == "backfill"
        assert first["runway"]["original_value"] is None
        assert first["runway"]["previous_value"] is None
        assert first["runway"]["source"] == "backfill"

        # Subsequent manual updates must NEVER overwrite original_value=None
        wb.update_stand(dep_key, "011")
        wb.update_runway(dep_key, "19")
        second = _fetch_flight("departure", "dep-null")["od_review"]
        assert second["stand"]["original_value"] is None
        assert second["stand"]["previous_value"] == "009"
        assert second["stand"]["source"] == "manual"
        assert second["runway"]["original_value"] is None
        assert second["runway"]["previous_value"] == "01"
        assert second["runway"]["source"] == "manual"
    finally:
        wb.close()
        db.close()


def test_noop_updates_and_stale_tokens_do_not_create_or_touch_revisions() -> None:
    airport_graph = _graph()
    gid = graph_id(airport_graph)
    dep = make_flight(
        "dep-noop",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position="009",
        org_runway="01",
    )
    db = create_flight_database([dep], ["departure"])
    dep_key = database_flight_key("departure", "dep-noop")
    wb = FlightWorkbench(airport_graph, flight_database=db)
    try:
        _seed_match(
            db,
            gid,
            "departure",
            "dep-noop",
            stand_ref="009",
            runway_ref="01",
            decoded_stand="009",
            decoded_runway="01",
            phase1_result="accepted",
            stage="trajectory",
        )
        before = _fetch_flight("departure", "dep-noop")
        assert before["od_review"] is None

        # Same stand / same runway -> no-op
        assert wb.update_stands_batch([dep_key], "009") == {"updated": 0, "invalidated_keys": []}
        assert wb.update_runways_batch([dep_key], "01") == {"updated": 0, "invalidated_keys": []}
        # Backfill with identical decoded values -> no-op
        snap = wb.od.preview([dep_key])[0]
        assert wb.backfill({dep_key: snap.token}, "both").updated == 0
        # Backfill with stale token -> no-op
        assert wb.backfill({dep_key: "stale-token"}, "both").updated == 0

        after = _fetch_flight("departure", "dep-noop")
        assert after["od_review"] is None
        assert after["updated_at"] == before["updated_at"]
        assert dep_key in db.match_results.get_by_keys(gid, [dep_key])

        # Perform one real revision, then repeat same value -> timestamp must NOT change
        wb.update_stand(dep_key, "010")
        rev_before = _fetch_flight("departure", "dep-noop")["od_review"]
        updated_before = _fetch_flight("departure", "dep-noop")["updated_at"]
        assert wb.update_stands_batch([dep_key], "010") == {"updated": 0, "invalidated_keys": []}
        assert _fetch_flight("departure", "dep-noop")["od_review"] == rev_before
        assert _fetch_flight("departure", "dep-noop")["updated_at"] == updated_before
    finally:
        wb.close()
        db.close()


def test_original_conflicts_and_stand_metadata_preserved_across_edits() -> None:
    airport_graph = _graph()
    dep = make_flight(
        "dep-conflict",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position=None,
        org_runway=None,
    )
    db = create_flight_database([dep], ["departure"])
    dep_key = database_flight_key("departure", "dep-conflict")
    initial_stand_ts = datetime(2024, 9, 1, 0, 30, tzinfo=UTC)
    with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE public.flights
            SET stand = NULL,
                stand_count = 2,
                stand_updated_at = %s,
                conflict_fields = '{"dep_stand_position": ["009", "010"],
                                    "org_runway": ["01", "19"],
                                    "number": ["CA1", "CA2"]}'::jsonb
            WHERE movement = 'departure' AND flight_id = 'dep-conflict'
            """,
            (initial_stand_ts,),
        )
        conn.commit()

    wb = FlightWorkbench(airport_graph, flight_database=db)
    try:
        wb.update_stand(dep_key, "009")
        wb.update_runway(dep_key, "01")
        row1 = _fetch_flight("departure", "dep-conflict")
        assert row1["conflict_fields"] == {"number": ["CA1", "CA2"]}
        assert row1["od_review"]["stand"]["original_value"] is None
        assert row1["od_review"]["stand"]["original_conflicts"] == ["009", "010"]
        assert row1["od_review"]["stand"]["original_stand_count"] == 2
        assert (
            datetime.fromisoformat(row1["od_review"]["stand"]["original_stand_updated_at"])
            == initial_stand_ts
        )
        assert row1["od_review"]["runway"]["original_value"] is None
        assert row1["od_review"]["runway"]["original_conflicts"] == ["01", "19"]

        # Second edit keeps original conflict snapshots intact
        wb.update_stand(dep_key, "010")
        wb.update_runway(dep_key, "19")
        row2 = _fetch_flight("departure", "dep-conflict")
        assert row2["od_review"]["stand"]["original_value"] is None
        assert row2["od_review"]["stand"]["original_conflicts"] == ["009", "010"]
        assert row2["od_review"]["stand"]["original_stand_count"] == 2
        assert row2["od_review"]["stand"]["previous_value"] == "009"
        assert row2["od_review"]["runway"]["original_value"] is None
        assert row2["od_review"]["runway"]["original_conflicts"] == ["01", "19"]
        assert row2["od_review"]["runway"]["previous_value"] == "01"
    finally:
        wb.close()
        db.close()


def test_legacy_od_review_compatibility() -> None:
    airport_graph = _graph()
    f_written = make_flight(
        "f-written",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position="010",
        org_runway="01",
    )
    f_rejected = make_flight(
        "f-rejected",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 2, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position="009",
        org_runway="18L",
    )
    db = create_flight_database([f_written, f_rejected], ["departure", "departure"])
    written_legacy = {
        "stand": {
            "action": "accepted",
            "value": "010",
            "written": True,
            "previous_value": "",
            "previous_stand_count": 0,
            "previous_stand_updated_at": None,
        },
        "runway": {
            "action": "accepted",
            "value": "01",
            "written": True,
            "previous_value": "18L",
        },
    }
    rejected_legacy = {
        "stand": {"action": "rejected", "value": "012"},
        "runway": {"action": "accepted", "value": "19"},
    }
    with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE public.flights SET od_review = %s::jsonb WHERE flight_id = 'f-written'",
            (json.dumps(written_legacy),),
        )
        cur.execute(
            "UPDATE public.flights SET od_review = %s::jsonb WHERE flight_id = 'f-rejected'",
            (json.dumps(rejected_legacy),),
        )
        conn.commit()

    k_written = database_flight_key("departure", "f-written")
    k_rejected = database_flight_key("departure", "f-rejected")
    wb = FlightWorkbench(airport_graph, flight_database=db)
    try:
        # Written legacy inherits original_value from legacy previous_value
        wb.update_stand(k_written, "009")
        w_row = _fetch_flight("departure", "f-written")
        assert w_row["od_review"]["stand"]["original_value"] is None
        assert w_row["od_review"]["stand"]["original_stand_count"] == 0
        assert w_row["od_review"]["stand"]["original_stand_updated_at"] is None
        assert w_row["od_review"]["stand"]["previous_value"] == "010"
        assert w_row["od_review"]["stand"]["source"] == "manual"
        assert w_row["od_review"]["stand"]["legacy"] == written_legacy["stand"]
        # Untouched runway legacy record stays untouched
        assert w_row["od_review"]["runway"] == written_legacy["runway"]

        wb.update_runway(k_written, "19")
        w_row2 = _fetch_flight("departure", "f-written")
        assert w_row2["od_review"]["runway"]["original_value"] == "18L"
        assert w_row2["od_review"]["runway"]["previous_value"] == "01"
        assert w_row2["od_review"]["runway"]["legacy"] == written_legacy["runway"]

        # Non-written legacy uses current value as baseline and retains legacy payload
        wb.update_stand(k_rejected, "011")
        r_row = _fetch_flight("departure", "f-rejected")
        assert r_row["od_review"]["stand"]["original_value"] == "009"
        assert r_row["od_review"]["stand"]["previous_value"] == "009"
        assert r_row["od_review"]["stand"]["legacy"] == rejected_legacy["stand"]
        assert r_row["od_review"]["runway"] == rejected_legacy["runway"]
    finally:
        wb.close()
        db.close()


def test_transaction_failure_rolls_back_labels_and_revisions(monkeypatch) -> None:
    airport_graph = _graph()
    gid = graph_id(airport_graph)
    dep = make_flight(
        "dep-rb",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position="009",
        org_runway="01",
    )
    db = create_flight_database([dep], ["departure"])
    dep_key = database_flight_key("departure", "dep-rb")
    _seed_match(
        db,
        gid,
        "departure",
        "dep-rb",
        stand_ref="010",
        runway_ref="19",
        decoded_stand="010",
        decoded_runway="19",
        phase1_result="label_conflict",
        stage="od_bounded",
        conflicts=["stand", "runway"],
    )
    wb = FlightWorkbench(airport_graph, flight_database=db)
    try:
        injected = db.database_error("simulated tx failure")

        def _boom(*_args, **_kwargs):
            raise injected

        monkeypatch.setattr(FlightMatchResultRepository, "delete_many", _boom)

        with pytest.raises(RuntimeError):
            wb.update_stand(dep_key, "010")
        assert _fetch_flight("departure", "dep-rb")["stand"] == "009"
        assert _fetch_flight("departure", "dep-rb")["od_review"] is None

        backfill = ODBackfill(
            db.postgres, gid, frozenset({"009", "010"}), frozenset({"01", "19"})
        )
        snap = backfill.preview([dep_key])[0]
        with pytest.raises(db.database_error):
            backfill.apply({dep_key: snap.token}, "both")
        after = _fetch_flight("departure", "dep-rb")
        assert after["stand"] == "009"
        assert after["org_runway"] == "01"
        assert after["od_review"] is None
    finally:
        wb.close()
        db.close()


def test_batch_updates_record_per_flight_history_efficiently() -> None:
    airport_graph = _graph()
    base = datetime(2024, 9, 1, 0, 0, tzinfo=UTC)
    count = 120
    flights = [
        make_flight(
            f"batch-{idx:03d}",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=base + timedelta(minutes=idx),
            movement="departure",
            dep_stand_position="009" if idx % 3 == 0 else (None if idx % 3 == 1 else f"S{idx:03d}"),
            org_runway="01" if idx % 2 == 0 else "18L",
        )
        for idx in range(count)
    ]
    db = create_flight_database(flights, ["departure"] * count)
    keys = [database_flight_key("departure", f"batch-{idx:03d}") for idx in range(count)]
    wb = FlightWorkbench(airport_graph, flight_database=db)
    try:
        t0 = time.perf_counter()
        stand_res = wb.update_stands_batch(keys, "009")
        elapsed = time.perf_counter() - t0
        # idx % 3 == 0 (40 flights) were already "009" -> skipped; 80 updated
        assert stand_res["updated"] == 80
        assert set(stand_res["invalidated_keys"]) == {k for i, k in enumerate(keys) if i % 3}
        assert elapsed < 5.0

        # Unchanged flight has no revision; None flight has original_value=None; S002 has S002
        assert _fetch_flight("departure", "batch-000")["od_review"] is None
        rev1 = _fetch_flight("departure", "batch-001")["od_review"]["stand"]
        assert rev1["original_value"] is None and rev1["previous_value"] is None
        rev2 = _fetch_flight("departure", "batch-002")["od_review"]["stand"]
        assert rev2["original_value"] == "S002" and rev2["previous_value"] == "S002"

        # Batch runway update preserves per-flight stand revisions
        runway_res = wb.update_runways_batch(keys, "01")
        assert runway_res["updated"] == 60
        assert set(runway_res["invalidated_keys"]) == set(keys[1::2])
        row1 = _fetch_flight("departure", "batch-001")
        assert row1["od_review"]["stand"] == rev1
        assert row1["od_review"]["runway"]["original_value"] == "18L"
        assert row1["od_review"]["runway"]["previous_value"] == "18L"
        assert _fetch_flight("departure", "batch-000")["od_review"] is None
    finally:
        wb.close()
        db.close()


@pytest.mark.parametrize(
    ("raw_legacy", "expected_original"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("009", "009"),
        (" 009 ", "009"),
    ],
)
def test_compute_od_mutation_normalizes_legacy_whitespace_and_preserves_legacy_dict(
    raw_legacy: Any,
    expected_original: Any,
) -> None:
    from flight.od_mutation import compute_od_mutation

    now = datetime(2026, 12, 15, 2, 10, tzinfo=UTC)
    legacy = {
        "action": "accepted",
        "value": "010",
        "written": True,
        "previous_value": raw_legacy,
        "previous_stand_count": 0,
        "previous_stand_updated_at": None,
    }
    mutation = compute_od_mutation(
        movement="departure",
        current_stand="010",
        current_stand_count=1,
        current_stand_updated_at=None,
        current_org_runway="01",
        current_dst_runway=None,
        current_conflicts={},
        current_od_review={"stand": legacy},
        stand="009",
        source="manual",
        now=now,
    )
    assert mutation is not None
    assert mutation.od_review["stand"]["original_value"] == expected_original
    assert mutation.od_review["stand"]["previous_value"] == "010"
    assert mutation.od_review["stand"]["legacy"] == legacy


@pytest.mark.parametrize(
    ("current_stand", "stand_count", "conflicts", "target_stand", "source", "should_mutate"),
    [
        ("009", 1, {}, "009", "manual", False),
        ("009", 2, {"dep_stand_position": ["009", "010"]}, "009", "manual", True),
        ("009", 2, {}, "009", "manual", True),
        (None, 0, {}, None, "manual", False),
        (None, 2, {"dep_stand_position": ["009", "010"]}, None, "manual", True),
        ("009", 2, {"dep_stand_position": ["009", "010"]}, "009", "backfill", False),
    ],
)
def test_compute_od_mutation_stand_conflict_resolution_rules(
    current_stand: str | None,
    stand_count: int,
    conflicts: dict[str, Any],
    target_stand: str | None,
    source: Any,
    should_mutate: bool,
) -> None:
    from flight.od_mutation import compute_od_mutation

    now = datetime(2026, 12, 15, 2, 10, tzinfo=UTC)
    mutation = compute_od_mutation(
        movement="departure",
        current_stand=current_stand,
        current_stand_count=stand_count,
        current_stand_updated_at=None,
        current_org_runway="01",
        current_dst_runway=None,
        current_conflicts=conflicts,
        current_od_review=None,
        stand=target_stand,
        source=source,
        now=now,
    )
    if not should_mutate:
        assert mutation is None
        return
    assert mutation is not None
    assert mutation.stand == target_stand
    assert mutation.stand_count == (0 if target_stand is None else 1)
    assert "dep_stand_position" not in mutation.conflict_fields
    assert mutation.od_review["stand"]["original_value"] == current_stand
    assert mutation.od_review["stand"]["previous_value"] == current_stand
    assert mutation.od_review["stand"]["original_stand_count"] == stand_count
    if "dep_stand_position" in conflicts:
        assert mutation.od_review["stand"]["original_conflicts"] == conflicts["dep_stand_position"]


@pytest.mark.parametrize(
    ("current_runway", "conflicts", "target_runway", "source", "should_mutate"),
    [
        ("01", {}, "01", "manual", False),
        ("01", {"org_runway": ["01", "19"]}, "01", "manual", True),
        (None, {}, None, "manual", False),
        (None, {"org_runway": ["01", "19"]}, None, "manual", True),
        ("01", {"org_runway": ["01", "19"]}, "01", "backfill", False),
    ],
)
def test_compute_od_mutation_runway_conflict_resolution_rules(
    current_runway: str | None,
    conflicts: dict[str, Any],
    target_runway: str | None,
    source: Any,
    should_mutate: bool,
) -> None:
    from flight.od_mutation import compute_od_mutation

    now = datetime(2026, 12, 15, 2, 10, tzinfo=UTC)
    mutation = compute_od_mutation(
        movement="departure",
        current_stand="009",
        current_stand_count=1,
        current_stand_updated_at=None,
        current_org_runway=current_runway,
        current_dst_runway="36L",
        current_conflicts=conflicts,
        current_od_review=None,
        runway=target_runway,
        source=source,
        now=now,
    )
    if not should_mutate:
        assert mutation is None
        return
    assert mutation is not None
    assert mutation.org_runway == target_runway
    assert mutation.dst_runway == "36L"
    assert "org_runway" not in mutation.conflict_fields
    assert mutation.od_review["runway"]["original_value"] == current_runway
    assert mutation.od_review["runway"]["previous_value"] == current_runway
    assert mutation.od_review["runway"]["original_conflicts"] == conflicts["org_runway"]


def test_manual_same_value_confirm_and_clear_resolve_db_conflicts_and_survive_rematch(
    monkeypatch,
) -> None:
    from path_map import Matcher, Path

    airport_graph = _graph()
    gid = graph_id(airport_graph)
    f_confirm = make_flight(
        "f-confirm",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position="009",
        org_runway="01",
    )
    f_clear = make_flight(
        "f-clear",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 2, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position=None,
        org_runway=None,
    )
    db = create_flight_database([f_confirm, f_clear], ["departure", "departure"])
    with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE public.flights
            SET stand_count = 2,
                conflict_fields = '{"dep_stand_position": ["009", "010"],
                                    "org_runway": ["01", "19"]}'::jsonb
            WHERE movement = 'departure'
            """
        )
        conn.commit()
    for fid in ("f-confirm", "f-clear"):
        _seed_match(
            db,
            gid,
            "departure",
            fid,
            stand_ref="009",
            runway_ref="01",
            decoded_stand="009",
            decoded_runway="01",
            phase1_result="accepted",
            stage="trajectory",
        )

    k_confirm = database_flight_key("departure", "f-confirm")
    k_clear = database_flight_key("departure", "f-clear")
    wb = FlightWorkbench(airport_graph, flight_database=db, match_workers=1)
    try:
        # Same-value confirmation clears conflicts and invalidates match
        assert wb.update_stands_batch([k_confirm], "009") == {
            "updated": 1, "invalidated_keys": [k_confirm],
        }
        assert wb.update_runways_batch([k_confirm], "01") == {
            "updated": 1, "invalidated_keys": [k_confirm],
        }
        c_row = _fetch_flight("departure", "f-confirm")
        assert c_row["stand"] == "009" and c_row["stand_count"] == 1
        assert c_row["org_runway"] == "01"
        assert c_row["conflict_fields"] == {}
        assert c_row["od_review"]["stand"]["original_conflicts"] == ["009", "010"]
        assert c_row["od_review"]["runway"]["original_conflicts"] == ["01", "19"]
        assert k_confirm not in db.match_results.get_by_keys(gid, [k_confirm])

        # Explicit clear on NULL with multi-value conflict clears conflicts and records revision
        assert wb.update_stands_batch([k_clear], None) == {
            "updated": 1, "invalidated_keys": [k_clear],
        }
        assert wb.update_runways_batch([k_clear], None) == {
            "updated": 1, "invalidated_keys": [k_clear],
        }
        cl_row = _fetch_flight("departure", "f-clear")
        assert cl_row["stand"] is None and cl_row["stand_count"] == 0
        assert cl_row["org_runway"] is None
        assert cl_row["conflict_fields"] == {}
        assert cl_row["od_review"]["stand"]["original_value"] is None
        assert cl_row["od_review"]["stand"]["original_conflicts"] == ["009", "010"]
        assert cl_row["od_review"]["runway"]["original_value"] is None
        assert cl_row["od_review"]["runway"]["original_conflicts"] == ["01", "19"]
        assert k_clear not in db.match_results.get_by_keys(gid, [k_clear])

        # Real matching pipeline re-match preserves od_review
        monkeypatch.setattr(
            Matcher,
            "match_with_diagnostics",
            lambda _self, _flight: (Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]), None),
        )
        wb.submit([k_confirm], force=True)
        wb.match_tasks.executor.submit(lambda: None).result(timeout=5)
        assert k_confirm in db.match_results.get_by_keys(gid, [k_confirm])
        assert _fetch_flight("departure", "f-confirm")["od_review"] == c_row["od_review"]
    finally:
        wb.close()
        db.close()


def test_large_batch_od_edits_and_backfill_sql_efficiency() -> None:
    """Verify 5,000-flight manual batch edit and 1,000-flight backfill SQL counts and latency."""
    from flight_database_fixture import reset_test_database
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    airport_graph = _graph()
    gid = graph_id(airport_graph)
    dsn = reset_test_database()
    total = 5000
    base = datetime(2024, 9, 1, 0, 0, tzinfo=UTC)
    now_ts = datetime.now(UTC)
    with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO public.flights (
                movement, flight_id, stand, stand_count, org_runway,
                start_time, end_time, point_count, effective_point_count,
                number_count, conflict_fields, updated_at
            ) VALUES (
                'departure', %s, %s, %s, %s,
                %s, %s, 2, 2,
                1, '{}'::jsonb, %s
            )
            """,
            [
                (
                    f"perf-{i:04d}",
                    "009" if i % 4 == 0 else (None if i % 4 == 1 else f"S{i % 50:02d}"),
                    0 if i % 4 == 1 else 1,
                    "01" if i % 2 == 0 else "18L",
                    base + timedelta(seconds=i),
                    base + timedelta(seconds=i + 60),
                    now_ts,
                )
                for i in range(total)
            ],
        )
        # Seed 1,000 match results for 1,000-flight backfill verification
        cur.executemany(
            """
            INSERT INTO public.flight_match_results (
                graph_id, movement, flight_id, status, stand_ref, runway_ref,
                edges_json, edge_count, total_length_m, observation_count,
                elapsed_seconds, source, config_json, diagnostics, updated_at
            ) VALUES (
                %s, 'departure', %s, 'success', '009', '01/19',
                '[["1","2",0],["2","3",0]]', 2, 100.0, 2,
                0.1, 'test', '{}'::jsonb, %s::jsonb, %s
            )
            """,
            [
                (
                    gid,
                    f"perf-{i:04d}",
                    json.dumps(
                        {
                            "phase1_result": "accepted" if i % 2 == 0 else "label_conflict",
                            "stage": "trajectory" if i % 2 == 0 else "od_bounded",
                            "movement": "departure",
                            "conflicts": [],
                            "decoded_od": {
                                "stand": "009",
                                "runway": "01",
                                "runways": ["01", "19"],
                            },
                        }
                    ),
                    now_ts,
                )
                for i in range(1000)
            ],
        )
        conn.commit()

    from flight.database import FlightDatabase

    db = FlightDatabase(dsn)
    wb = FlightWorkbench(airport_graph, flight_database=db)
    sql_statements: list[str] = []

    update_batches: list[int] = []

    def _track_sql(_conn, _cursor, statement, params, _ctx, executemany):
        operation = statement.strip().split(None, 1)[0].upper()
        sql_statements.append(operation)
        if operation == "UPDATE":
            update_batches.append(len(params) if executemany else 1)

    event.listen(Engine, "before_cursor_execute", _track_sql)
    try:
        # 1. 1,000-flight batch OD backfill
        backfill_keys = [database_flight_key("departure", f"perf-{i:04d}") for i in range(1000)]
        snaps = wb.od.preview(backfill_keys, field="both")
        tokens = {s.flight_key: s.token for s in snaps}

        sql_statements.clear()
        t0 = time.perf_counter()
        bf_out = wb.backfill(tokens, "both")
        bf_elapsed = time.perf_counter() - t0
        # i % 4 == 0 and i % 2 == 0 -> already (009, 01) -> 250 skipped; 750 updated
        assert bf_out.updated == 750
        assert bf_out.preserved + bf_out.invalidated == 750
        assert bf_out.invalidated == len(bf_out.invalidated_keys)
        assert bf_elapsed < 10.0
        # 1 SELECT FOR UPDATE + bulk UPDATE + 1 DELETE (no per-flight SELECTs)
        assert sql_statements.count("SELECT") == 1
        assert sql_statements.count("DELETE") == 1

        # The fixture alternates stand-only and combined OD changes in primary-key order.
        assert sorted(update_batches) == [250, 500]
        update_batches.clear()

        # 2. 5,000-flight manual batch stand edit
        all_keys = [database_flight_key("departure", f"perf-{i:04d}") for i in range(total)]
        sql_statements.clear()
        t1 = time.perf_counter()
        res_stand = wb.update_stands_batch(all_keys, "009")
        stand_elapsed = time.perf_counter() - t1
        # First 1000 are now all "009" (backfilled); remaining 4000 have 1000 already "009" -> 3000
        assert res_stand["updated"] == 3000
        assert len(res_stand["invalidated_keys"]) == 3000
        assert stand_elapsed < 10.0
        # 1 resolve SELECT + 1 SELECT FOR UPDATE + 1 executemany UPDATE + chunked DELETE (500/chunk)
        assert sql_statements.count("SELECT") <= 2
        assert update_batches == [3000]
        assert sql_statements.count("DELETE") == 6
    finally:
        event.remove(Engine, "before_cursor_execute", _track_sql)
        wb.close()
        db.close()


def test_final_path_fallback_per_endpoint() -> None:
    graph = _graph()
    gid = graph_id(graph)
    dep = make_flight(
        "fallback",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=UTC),
        movement="departure",
        dep_stand_position="009",
    )
    db = create_flight_database([dep], ["departure"])
    key = database_flight_key("departure", "fallback")
    wb = FlightWorkbench(graph, flight_database=db)
    try:
        for decoded, expected in [(None, "36R"), ("INVALID", "36R"), ("01", "01")]:
            _seed_match(
                db, gid, "departure", "fallback",
                stand_ref="009", runway_ref="36R",
                decoded_stand=None, decoded_runway=decoded, phase1_result="incomplete_od",
            )
            item, = wb.od.preview([key])
            assert (item.decoded_stand, item.decoded_runway) == ("009", expected)
        _seed_match(
            db, gid, "departure", "fallback",
            stand_ref="009", runway_ref="36R",
            decoded_stand=None, decoded_runway=None, phase1_result="incomplete_od",
        )
        item, = wb.od.preview([key], field="runway")
        assert item.runway is None and item.decoded_runway == "36R"
        outcome = wb.backfill({key: item.token}, "runway")
        assert (outcome.updated, outcome.invalidated) == (1, 1)
        row = _fetch_flight("departure", "fallback")
        assert (row["stand"], row["org_runway"]) == ("009", "36R")
    finally:
        wb.close()
        db.close()
