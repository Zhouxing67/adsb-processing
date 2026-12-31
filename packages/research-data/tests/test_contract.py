"""Synthetic snapshot, independent of PostgreSQL and the ingestion project."""

import json
from datetime import UTC, datetime, timedelta, timezone

import pyarrow as pa
import pytest

from research_data import (
    ARRIVAL_EVENTS,
    DEPARTURE_EVENTS,
    FLIGHTS_SCHEMA,
    SCHEMA_VERSION,
    TIMING_EVENTS_SCHEMA,
    Manifest,
    Movement,
    flight_key,
)
from research_data.manifest import TableFile

T = datetime(2024, 7, 1, 8, 0, 0, 123456, tzinfo=timezone(timedelta(hours=8)))


def test_business_key_preserves_source_id():
    key = flight_key("ZBAA", "arrival", " 001:/%航")
    assert key == "ZBAA:arrival:%20001%3A%2F%25%E8%88%AA"
    assert (
        len(
            {
                flight_key("ZBAA", "arrival", "01"),
                flight_key("ZBAA", "arrival", "1"),
                flight_key("ZBAA", "departure", "01"),
                flight_key("ZBAD", "arrival", "01"),
                flight_key("ZBAA", "arrival", "%30%31"),
            }
        )
        == 5
    )
    with pytest.raises(ValueError, match="ICAO"):
        flight_key("北京首都", "arrival", "01")


def test_required_fields_and_units():
    assert SCHEMA_VERSION == "1.0.0"
    assert ARRIVAL_EVENTS == ("aldt", "runway_exit", "aibt")
    assert DEPARTURE_EVENTS == ("aobt", "runway_entry", "atot")
    for schema in (FLIGHTS_SCHEMA, TIMING_EVENTS_SCHEMA):
        assert len(set(schema.names)) == len(schema)
        assert not schema.field("flight_key").nullable
        assert "flight_pk" not in schema.names
        for field in schema:
            if field.name.endswith("_at") or field.name in ARRIVAL_EVENTS + DEPARTURE_EVENTS:
                assert field.type == pa.timestamp("us", tz="UTC")
            if field.name.endswith("_s"):
                assert field.type == pa.float64()
    assert {f.name for f in TIMING_EVENTS_SCHEMA if not f.nullable} == {
        "flight_key",
        "event",
        "evidence_present",
    }


def _flight(identifier: str, movement: Movement, **values: object) -> dict[str, object]:
    return (
        dict(
            flight_key=flight_key("ZBAA", movement, identifier),
            airport="ZBAA",
            movement=movement,
            flight_id=identifier,
            observation_count=0,
            effective_observation_count=0,
            stand_conflict=False,
            runway_conflict=False,
            original_stand_known=True,
            original_runway_known=True,
            source_updated_at=T,
        )
        | values
    )


def test_snapshot_preserves_missing_uncertain_and_revised_values():
    arrival = _flight(
        "01",
        "arrival",
        stand="005",
        stand_revision_source="backfill",
        stand_revised_at=T,
        runway="01",
        original_runway="01",
        aldt=T,
        aldt_source="reported",
        aibt=T + timedelta(seconds=701.5),
        aibt_source="model_estimated",
        taxi_in_s=701.5,
        timing_source_matches=False,
    )
    departure = _flight(
        "01",
        "departure",
        aobt=T,
        aobt_source="track_observed",
        aobt_confidence="high",
        atot=T + timedelta(minutes=15),
        taxi_out_s=900.0,
        atot_source="reported",
        observation_count=20,
        effective_observation_count=12,
    )
    shared = _flight(
        "02",
        "arrival",
        track_role="secondary",
        sample_tier="shared_track",
        block_source_tier="missing",
        aldt_source="missing",
        runway_exit_source="missing",
        aibt_source="missing",
    )
    pending = _flight("03", "arrival", stand="006", original_stand_known=False)
    flights = pa.Table.from_pylist([arrival, departure, shared, pending], schema=FLIGHTS_SCHEMA)
    for field in FLIGHTS_SCHEMA:
        if not field.nullable:
            assert flights[field.name].null_count == 0
    a, d, s, p = flights.to_pylist()
    assert a["aldt"] == datetime(2024, 7, 1, 0, 0, 0, 123456, tzinfo=UTC)
    assert (a["stand"], a["original_stand"], a["original_stand_known"]) == ("005", None, True)
    assert p["original_stand"] is None and not p["original_stand_known"]
    assert a["timing_source_matches"] is False and p["timing_source_matches"] is None
    assert a["taxi_in_s"] == 701.5 and d["taxi_out_s"] == 900
    assert s["sample_tier"] == "shared_track" and s["aldt"] is None

    rows = []
    for flight in (a, d, s, p):
        events = ARRIVAL_EVENTS if flight["movement"] == "arrival" else DEPARTURE_EVENTS
        for event in events:
            row = dict(
                flight_key=flight["flight_key"],
                event=event,
                event_at=flight[event],
                source=flight[event + "_source"],
                confidence=flight[event + "_confidence"],
                evidence_present=flight[event + "_source"] is not None,
            )
            if flight is a and event == "aibt":
                row.update(method="duration_model", reasons=[])
            if flight is s:
                row.update(method="missing", reasons=["shared_track"])
            rows.append(row)
    evidence = pa.Table.from_pylist(rows, schema=TIMING_EVENTS_SCHEMA).to_pylist()
    assert len({(e["flight_key"], e["event"]) for e in evidence}) == 12
    by_key = {f["flight_key"]: f for f in flights.to_pylist()}
    for detail in evidence:
        summary = by_key[detail["flight_key"]]
        name = detail["event"]
        assert summary[name] == detail["event_at"]
        assert summary[name + "_source"] == detail["source"]
        assert summary[name + "_confidence"] == detail["confidence"]
    assert evidence[2]["method"] == "duration_model" and evidence[2]["reasons"] == []
    assert evidence[3]["confidence"] == "high"
    assert evidence[6]["evidence_present"] and evidence[6]["reasons"] == ["shared_track"]
    assert not evidence[9]["evidence_present"] and evidence[9]["reasons"] is None


def test_manifest_json_shape():
    def table(name: str, rows: int) -> TableFile:
        return {"file": f"{name}.parquet", "rows": rows, "size_bytes": 100, "sha256": "0" * 64}

    now = "2024-07-02T00:00:00Z"
    manifest: Manifest = {
        "contract": "airport-surface",
        "schema_version": SCHEMA_VERSION,
        "dataset_id": "test-01",
        "created_at": now,
        "airport": {
            "icao": "ZBAA",
            "name": "北京首都",
            "timezone": "Asia/Shanghai",
            "graph_id": "sha256:" + "1" * 64,
        },
        "producer": {"name": "fixture", "version": "1", "git_commit": None, "git_dirty": None},
        "source": {"snapshot_at": now, "selection": "all_airport_flights", "ingest_batches": None},
        "surface_build": None,
        "tables": {"flights": table("flights", 4), "timing_events": table("timing_events", 12)},
        "quality_summary": {"arrival_count": 3, "departure_count": 1},
        "warnings": [],
    }
    assert set(manifest) == Manifest.__required_keys__
    assert json.loads(json.dumps(manifest)) == manifest
