"""Producer regression tests. Only the isolated fixture database receives writes."""

import json
from datetime import UTC, datetime

import networkx as nx
import pytest
from flight_database_fixture import reset_test_database
from pyproj import Proj
from sqlalchemy import text
from typer.testing import CliRunner

from adsb_cli import app
from adsb_processing.airport_surface import AirportGraph, GraphMetadata, graph_id
from adsb_processing.db import PostgresConnection
from adsb_processing.research_export import publish_snapshot, read_flight_snapshot, reader
from adsb_processing.research_export.flights import flight_record
from adsb_processing.research_export.timings import _bound
from research_data import FLIGHTS_SCHEMA, TIMING_EVENTS_SCHEMA, open_dataset


def test_export_cli_creates_distinct_versions(tmp_path, monkeypatch):
    from adsb_cli.surface import _common
    from adsb_processing.airport_surface import save_graph
    from scripts.audit_research_dataset import audit

    dsn = reset_test_database()
    db = PostgresConnection(dsn)
    try:
        with db.session(write=True) as session:
            session.execute(
                text("""
                INSERT INTO public.flights (movement,flight_id,dst_name)
                VALUES ('arrival','01','北京首都')
            """)
            )
    finally:
        db.close()

    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"), metadata=GraphMetadata("ZBAA"))
    monkeypatch.chdir(tmp_path)
    save_graph(graph, tmp_path / "airport.json")
    (tmp_path / "config.local.toml").write_text(
        'graph_path = "airport.json"\n[database]\ndsn = ' + json.dumps(dsn), encoding="utf-8"
    )
    runner = CliRunner()
    for _ in range(2):
        result = runner.invoke(app, ["dataset", "export", "--output", "snapshots"])
        assert result.exit_code == 0, result.output
        assert "No surface build" in result.output
    versions = list((tmp_path / "snapshots" / "ZBAA").iterdir())
    assert len(versions) == 2
    for path in versions:
        dataset = open_dataset(path)
        assert dataset.metadata["airport"]["name"] == _common.DEFAULT_AIRPORT
        assert dataset.metadata["quality_summary"]["events_without_evidence"] == 3
        dataset.validate()

    baseline = open_dataset(versions[0])
    assert audit(baseline, live=True)["database"] == {
        "flights": 1,
        "events": 3,
        "different_events": 0,
        "changed_versions": 0,
        "different_flight_values": 0,
    }
    db = PostgresConnection(dsn)
    try:
        with db.session(write=True) as session:
            session.execute(
                text("""
                INSERT INTO public.flight_surface_profiles
                    (flight_pk, airport, movement, timing_evidence, timing_computed_at)
                SELECT flight_pk, dst_name, movement, :evidence, now() FROM public.flights
            """),
                {"evidence": json.dumps({"aibt": {"method": "missing", "reasons": []}})},
            )
    finally:
        db.close()
    changed = audit(baseline, live=True)["database"]
    assert changed["different_events"] == 1
    assert changed["changed_versions"] == 1
    assert changed["different_flight_values"] == 0


def test_duration_audit_distinguishes_withdrawn_missing_and_wrong_values():
    from datetime import timedelta

    import duckdb
    import pyarrow as pa

    from scripts.audit_research_dataset import durations

    start = datetime(2024, 7, 1, tzinfo=UTC)
    end = start + timedelta(seconds=100, microseconds=123456)
    arrival = dict(movement="arrival", aldt=start, aibt=end)
    flights = pa.Table.from_pylist(
        [
            dict(arrival, taxi_in_s=100.123456),
            dict(arrival, timing_reasons=["turnaround_inversion"]),
            dict(arrival, taxi_in_s=100),
            dict(movement="arrival"),
            dict(movement="departure", aobt=start, atot=end, taxi_out_s=100.123456),
        ],
        schema=FLIGHTS_SCHEMA,
    )
    with duckdb.connect() as db:
        db.register("flights", flights)
        results = durations(db)
    inbound = next(r for r in results if r["metric"] == "taxi_in_s")
    assert inbound["present"] == 2
    assert inbound["missing"] == inbound["withdrawn"] == inbound["mismatches"] == 1
    assert sum(r["mismatches"] for r in results) == 1


def test_event_bounds_require_offset():
    with pytest.raises(ValueError, match="UTC offset"):
        _bound("2024-07-01T12:00:00")


@pytest.mark.parametrize(
    ("history", "original", "known", "conflict"),
    [
        ({}, "005", True, True),
        ({"original_value": None, "previous_value": "006"}, None, True, False),
        ({"original_value": "003", "original_conflicts": ["003", "005"]}, "003", True, True),
        ({"written": True, "previous_value": " 002 "}, "002", True, None),
        ({"written": True, "previous_value": " "}, None, True, None),
        ({"previous_value": "004"}, None, False, None),
        ({"written": True}, None, False, None),
        ({"written": False, "value": "006"}, "005", True, False),
        ({"action": "rejected", "value": "006"}, "005", True, False),
    ],
)
def test_original_stand_is_not_a_fallback_to_current(history, original, known, conflict):
    row = flight_record(
        dict(
            flight_id="01",
            movement="arrival",
            stand="005",
            runway=None,
            od_review={"stand": history} if history else None,
            conflict_fields={"stand": ["005", "006"]} if not history else {},
            timing_evidence=None,
        ),
        "ZBAA",
    )
    assert row["stand"] == "005"
    assert row["original_stand"] == original
    assert row["original_stand_known"] is known
    assert row["original_stand_conflict"] is conflict
    assert row["stand_conflict"] is (not history)


@pytest.mark.parametrize("conflict", [False, True])
def test_rejected_legacy_baseline_survives_manual_edit(conflict):
    from adsb_processing.flight.od_mutation import compute_od_mutation

    history = {"stand": {"action": "rejected", "value": "012"}}
    conflicts = {"stand": ["009", "012"]} if conflict else {}
    mutation = compute_od_mutation(
        current_stand="009",
        current_runway=None,
        current_conflicts=conflicts,
        current_od_review=history,
        stand="011",
        source="manual",
        now=datetime(2024, 7, 1, tzinfo=UTC),
    )
    assert mutation
    for current, review, issues in [
        ("009", history, conflicts),
        (mutation.stand, mutation.od_review, mutation.conflict_fields),
    ]:
        row = flight_record(
            dict(
                flight_id="01",
                movement="arrival",
                stand=current,
                runway=None,
                od_review=review,
                conflict_fields=issues,
                timing_evidence=None,
            ),
            "ZBAA",
        )
        assert row["original_stand_known"] and row["original_stand"] == "009"
        assert row["original_stand_conflict"] is conflict


def test_read_only_snapshot_includes_unprocessed_and_stale_flights(monkeypatch, tmp_path):
    db = PostgresConnection(reset_test_database())
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"), metadata=GraphMetadata("ZBAA"))
    gid = graph_id(graph)
    try:
        with db.session(write=True) as session:
            session.execute(
                text("""
                INSERT INTO public.flights
                  (movement,flight_id,org_name,dst_name,source_month,stand,od_review,updated_at)
                VALUES ('arrival','01','other','PEK','2024-07','005',:review,'2024-07-02Z'),
                       ('departure','01','PEK','other',NULL,NULL,NULL,'2024-07-02Z'),
                       ('arrival','02','PEK','other','2024-08',NULL,NULL,'2024-07-02Z'),
                       ('departure','02','other','PEK','2024-08',NULL,NULL,'2024-07-02Z')
            """),
                {
                    "review": json.dumps(
                        {
                            "stand": {
                                "original_value": None,
                                "source": "backfill",
                                "updated_at": "2024-07-02T08:00:00+08:00",
                            }
                        }
                    )
                },
            )
            session.execute(
                text("""
                INSERT INTO public.ingest_batches
                  (source_month,source_file,arr_rows,arr_flights,dep_rows,dep_flights)
                VALUES ('2024-07','C:/private/07.csv',1,1,0,0),('2024-08','08.csv',1,1,1,1)
            """)
            )
            session.execute(
                text("""
                INSERT INTO public.surface_builds(graph_id,airport,stale,stale_reason)
                VALUES (:gid,'PEK',true,'matches_updated')
            """),
                {"gid": gid},
            )
            session.execute(
                text("""
                INSERT INTO public.flight_surface_profiles
                  (flight_pk,movement,airport,timing_graph_id,timing_updated_at,aldt,aibt,
                   taxi_in_s,timing_evidence,block_source_tier,sample_tier,
                   uses_post_hoc_track,uses_paired_turnaround)
                SELECT flight_pk,movement,'PEK','old','2024-07-01Z','2024-07-01T00:00:00Z',
                   '2024-07-01T00:10:00Z',600,:evidence,'model_estimated','estimated',true,false
                FROM public.flights WHERE dst_name='PEK' AND movement='arrival'
            """),
                {
                    "evidence": json.dumps(
                        {
                            "stand": "003",
                            "reasons": ["test"],
                            "runway_exit": {
                                "source": "missing",
                                "method": "missing",
                                "reasons": ["no_exit"],
                            },
                            "aibt": {
                                "source": "model_estimated",
                                "confidence": "low",
                                "method": "duration_model",
                                "reasons": [],
                                "lower": "2024-07-01T08:09:00+08:00",
                                "upper": "2024-07-01T00:11:00Z",
                            },
                            "includes_deleted_fast": False,
                        }
                    )
                },
            )

        read = reader._read_flights

        def check_transaction(session, airport, batch_size):
            assert session.scalar(text("SHOW transaction_read_only")) == "on"
            assert session.scalar(text("SHOW transaction_isolation")) == "repeatable read"
            with db.session(write=True) as other:
                other.execute(text("UPDATE public.flights SET stand='changed'"))
            return read(session, airport, batch_size)

        with monkeypatch.context() as patch:
            patch.setattr(reader, "_read_flights", check_transaction)
            snapshot = read_flight_snapshot(
                db, graph, airport_name="PEK", timezone="Asia/Shanghai", batch_size=1
            )
        assert snapshot.airport["graph_id"] == gid
        assert snapshot.surface_build and snapshot.surface_build["stale"]
        assert [b["source_file"] for b in snapshot.source["ingest_batches"]] == ["07.csv"]
        assert snapshot.flights.schema == FLIGHTS_SCHEMA
        arrival, departure = snapshot.flights.to_pylist()
        assert arrival["flight_key"] == "ZBAA:arrival:01"
        assert arrival["stand"] == "005" and arrival["original_stand"] is None
        assert arrival["stand_revision_source"] == "backfill"
        assert arrival["stand_revised_at"] == datetime(2024, 7, 2, tzinfo=UTC)
        assert arrival["timing_stand"] == "003"
        assert arrival["timing_graph_matches"] is False
        assert arrival["timing_source_matches"] is False
        assert arrival["taxi_in_s"] == 600
        assert arrival["aibt_source"] == "model_estimated"
        assert arrival["aibt_confidence"] == "low"
        assert arrival["timing_reasons"] == ["test"]
        assert arrival["includes_deleted_fast"] is False
        assert departure["flight_key"] == "ZBAA:departure:01"
        assert departure["effective_observation_count"] == 0
        assert departure["timing_source_matches"] is None
        assert departure["timing_graph_matches"] is None
        assert departure["sample_tier"] is None
        assert snapshot.timing_events.schema == TIMING_EVENTS_SCHEMA
        aldt, exit_event, block, *out = snapshot.timing_events.to_pylist()
        assert aldt["event_at"] == arrival["aldt"] and not aldt["evidence_present"]
        assert exit_event["evidence_present"] and exit_event["event_at"] is None
        assert exit_event["reasons"] == ["no_exit"]
        assert block["method"] == "duration_model" and block["reasons"] == []
        assert block["lower_at"] == datetime(2024, 7, 1, 0, 9, tzinfo=UTC)
        assert block["upper_at"] == datetime(2024, 7, 1, 0, 11, tzinfo=UTC)
        assert [row["event"] for row in out] == ["aobt", "runway_entry", "atot"]
        assert all(not row["evidence_present"] and row["reasons"] is None for row in out)
        path = publish_snapshot(snapshot, tmp_path)
        published = open_dataset(path)
        assert published.evidence().timing_events().equals(snapshot.timing_events)
        assert published.metadata["quality_summary"]["events_without_evidence"] == 4
        assert published.metadata["quality_summary"]["timing_graph_matches_false"] == 1
        assert published.metadata["dataset_id"] == path.name
        assert path.parent == tmp_path / "ZBAA"
        with pytest.raises(ValueError, match="Airport mismatch"):
            read_flight_snapshot(db, graph, airport_name="other", timezone="UTC")
        new_graph = AirportGraph(
            nx.MultiGraph(), Proj("EPSG:32650"), metadata=GraphMetadata("ZBAD")
        )
        empty = read_flight_snapshot(db, new_graph, airport_name="empty", timezone="UTC")
        assert empty.flights.schema == FLIGHTS_SCHEMA and len(empty.flights) == 0
        assert empty.surface_build is None
        assert len(empty.timing_events) == 0
        with pytest.raises(ValueError, match="Empty airport"):
            publish_snapshot(empty, tmp_path)
    finally:
        db.close()

    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    result = runner.invoke(app, ["dataset", "verify", str(path)])
    assert result.exit_code == 0, result.output
    assert "matches_updated" in result.output and "Validation passed" in result.output
    (path / "timing_events.parquet").write_bytes(b"damaged")
    failed = runner.invoke(app, ["dataset", "verify", str(path)])
    assert failed.exit_code == 1 and "SHA-256" in failed.output
