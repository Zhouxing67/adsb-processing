"""Exercise the published contract without database or project fixtures."""

import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from research_data import (
    ARRIVAL_EVENTS,
    DEPARTURE_EVENTS,
    FLIGHTS_SCHEMA,
    TIMING_EVENTS_SCHEMA,
    DatasetError,
    flight_key,
    write_dataset,
)

from taxi_prediction import load_taxi_in
from taxi_prediction.audit import audit_taxi_in
from taxi_prediction.cli import main

NOW = datetime(2024, 10, 31, 16, 1, tzinfo=UTC)
KEY = flight_key("ZBAA", "arrival", "A/一")


def publish(path, *, seconds=90.125, include_arrivals=True, extra_dates=None):
    flights, events = [], []
    ids = ["D"]
    if include_arrivals:
        ids += ["A/一", "missing", "withdrawn"]
    extra_dates = extra_dates or {}
    ids.extend(extra_dates)
    for identifier in ids:
        arrival = identifier != "D"
        movement = "arrival" if arrival else "departure"
        key = flight_key("ZBAA", movement, identifier)
        row = dict(
            flight_key=key,
            airport="ZBAA",
            movement=movement,
            flight_id=identifier,
            original_stand_known=identifier != "missing",
            original_runway_known=True,
            stand="revised",
            runway_conflict=False,
            stand_conflict=False,
            observation_count=0,
            effective_observation_count=0,
            source_updated_at=NOW,
        )
        if identifier in ("A/一", "withdrawn") or identifier in extra_dates:
            start = extra_dates.get(identifier, NOW)
            row.update(
                aldt=start,
                aibt=start + timedelta(seconds=90.125),
                aldt_source="track_fit",
                aibt_source="model_estimated",
                aibt_confidence="low",
                sample_tier="example",
            )
            if identifier == "withdrawn":
                row["timing_reasons"] = ["turnaround_inversion"]
            else:
                row["taxi_in_s"] = seconds
        flights.append(row)
        for event in ARRIVAL_EVENTS if arrival else DEPARTURE_EVENTS:
            present = identifier != "missing"
            events.append(
                dict(
                    flight_key=key,
                    event=event,
                    event_at=row.get(event),
                    evidence_present=present,
                    source=row.get(event + "_source"),
                    confidence=row.get(event + "_confidence"),
                    method="test" if present else None,
                    lower_at=row.get(event),
                    reasons=["example"] if present else None,
                )
            )
    write_dataset(
        path,
        info={
            "dataset_id": "test",
            "created_at": NOW.isoformat(),
            "airport": {
                "icao": "ZBAA",
                "name": "PEK",
                "timezone": "Asia/Shanghai",
                "graph_id": "g",
            },
            "producer": {"name": "test", "version": "1", "git_commit": None, "git_dirty": None},
            "source": {
                "snapshot_at": NOW.isoformat(),
                "selection": "all_airport_flights",
                "ingest_batches": None,
            },
            "surface_build": None,
            "quality_summary": {},
            "warnings": ["example"],
        },
        flights=pa.Table.from_pylist(flights, schema=FLIGHTS_SCHEMA),
        timing_events=pa.Table.from_pylist(events[::-1], schema=TIMING_EVENTS_SCHEMA),
    )
    return path


@pytest.fixture
def snapshot(tmp_path):
    return publish(tmp_path / "snapshot")


def test_unfiltered_task_and_keyed_evidence(snapshot):
    task = load_taxi_in(snapshot)
    assert task.task_name == "taxi_in_at_aldt"
    assert task.dataset_id == "test"
    assert set(task.flight_keys) == {KEY, "ZBAA:arrival:missing", "ZBAA:arrival:withdrawn"}
    assert task.targets.index.equals(task.flight_keys)
    assert task.targets.at[KEY, "prediction_at"] == NOW
    assert task.targets.at[KEY, "target_s"] == 90.125
    assert task.targets.at[KEY, "end_source"] == "model_estimated"
    assert task.targets.at[KEY, "end_confidence"] == "low"
    assert task.targets["target_s"].isna().sum() == 2
    assert task.targets.at["ZBAA:arrival:withdrawn", "timing_reasons"] == ("turnaround_inversion",)
    assert set(task.evidence.index) == {(k, e) for k in task.flight_keys for e in ["aldt", "aibt"]}
    assert task.evidence.at[(KEY, "aibt"), "lower_at"] == NOW + timedelta(seconds=90.125)
    assert task.evidence.at[(KEY, "aibt"), "reasons"] == ("example",)
    assert not task.evidence.at[("ZBAA:arrival:missing", "aldt"), "evidence_present"]
    assert task.flights["original_stand"].isna().all()
    assert not {"stand", "taxi_in_s", "sample_tier", "aibt"} & set(task.flights)


def test_views_are_isolated(snapshot):
    task = load_taxi_in(snapshot)
    targets = task.targets
    attributes = task.columns(["original_stand"])
    targets.loc[KEY, "target_s"] = 0
    attributes.loc[KEY, "original_stand"] = "changed"
    task.metadata["warnings"].clear()
    assert task.targets.at[KEY, "target_s"] == 90.125
    assert task.flights["original_stand"].isna().all()
    assert task.metadata["warnings"] == ["example"]


def test_cli(snapshot, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["taxi", "audit", str(snapshot)])
    assert main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["local_prediction_months"] == {"2024-11": 2}
    assert report["original_od"]["original_stand"] == {"unknown": 1, "known_empty": 2}
    assert report["missing_target_with_endpoints"] == 1
    assert report["without_evidence"] == 2
    assert {"aldt": None, "aibt": None, "count": 1} in report["source_pairs"]


def test_mismatch_reported_without_rewriting_label(tmp_path, monkeypatch, capsys):
    path = publish(tmp_path / "bad", seconds=91)
    assert load_taxi_in(path).targets.at[KEY, "target_s"] == 91
    monkeypatch.setattr(sys, "argv", ["taxi", "audit", str(path)])
    assert main() == 1
    assert json.loads(capsys.readouterr().out)["mismatch_examples"] == [KEY]


def test_departures_only(tmp_path):
    task = load_taxi_in(publish(tmp_path / "d", include_arrivals=False))
    assert task.flight_keys.empty and task.evidence.empty
    assert audit_taxi_in(task)["source_pairs"] == []


def test_corruption_rejected(snapshot):
    (snapshot / "timing_events.parquet").write_bytes(b"bad")
    with pytest.raises(DatasetError, match="mismatch"):
        load_taxi_in(snapshot)


def test_optional_columns_do_not_change_task(snapshot):
    before = load_taxi_in(snapshot)
    manifest = snapshot / "manifest.json"
    data = json.loads(manifest.read_text("utf-8"))
    for name, entry in data["tables"].items():
        path = snapshot / entry["file"]
        table = pq.read_table(path)
        pq.write_table(table.append_column("extra", pa.array(range(len(table)))), path)
        entry.update(
            size_bytes=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest()
        )
    manifest.write_text(json.dumps(data), encoding="utf-8")
    after = load_taxi_in(snapshot)
    for name in ["flights", "targets", "evidence"]:
        pd.testing.assert_frame_equal(getattr(before, name), getattr(after, name))
