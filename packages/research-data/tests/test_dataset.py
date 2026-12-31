"""Publication, projection and integrity checks on local Parquet files."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pytest

from research_data import (
    ARRIVAL_EVENTS,
    DEPARTURE_EVENTS,
    FLIGHTS_SCHEMA,
    TIMING_EVENTS_SCHEMA,
    DatasetError,
    DatasetInfo,
    flight_key,
    open_dataset,
    write_dataset,
)

NOW = datetime(2024, 7, 1, 0, 0, 0, 123456, tzinfo=UTC)
INFO: DatasetInfo = {
    "dataset_id": "v1",
    "created_at": NOW.isoformat(),
    "airport": {"icao": "ZBAA", "name": "北京首都", "timezone": "Asia/Shanghai", "graph_id": "g"},
    "producer": {"name": "fixture", "version": "1", "git_commit": None, "git_dirty": None},
    "source": {
        "snapshot_at": NOW.isoformat(),
        "selection": "all_airport_flights",
        "ingest_batches": [],
    },
    "surface_build": None,
    "quality_summary": {},
    "warnings": ["模拟数据"],
}


def _tables() -> tuple[pa.Table, pa.Table]:
    flights = []
    events = []
    for identifier in ("01", "02/三"):
        key = flight_key("ZBAA", "arrival", identifier)
        time = NOW if identifier == "01" else None
        flights.append(
            dict(
                flight_key=key,
                airport="ZBAA",
                movement="arrival",
                flight_id=identifier,
                observation_count=0,
                effective_observation_count=0,
                stand_conflict=False,
                runway_conflict=False,
                original_stand_known=True,
                original_runway_known=True,
                source_updated_at=NOW,
                timing_graph_id="g" if time else None,
                timing_graph_matches=True if time else None,
                timing_source_updated_at=NOW if time else None,
                timing_source_matches=True if time else None,
                aldt=time,
                aldt_source="reported" if time else None,
            )
        )
        for name in ARRIVAL_EVENTS:
            value = time if name == "aldt" else None
            events.append(
                dict(
                    flight_key=key,
                    event=name,
                    event_at=value,
                    evidence_present=value is not None,
                    source="reported" if value else None,
                    reasons=[] if value else None,
                )
            )
    return (
        pa.Table.from_pylist(flights, schema=FLIGHTS_SCHEMA),
        pa.Table.from_pylist(events[::-1], schema=TIMING_EVENTS_SCHEMA),
    )


@pytest.fixture
def snapshot(tmp_path: Path) -> Path:
    flights, events = _tables()
    target = tmp_path / "机场=首都"
    write_dataset(target, info=INFO, flights=flights, timing_events=events)
    return target


def test_roundtrip(snapshot: Path):
    flights, events = _tables()
    dataset = open_dataset(str(snapshot))
    dataset.validate()
    assert dataset.flights().equals(flights)
    assert dataset.evidence().timing_events().equals(events)
    cols = ["aldt", "flight_key"]
    assert dataset.flights(cols).equals(flights.select(cols))
    assert dataset.evidence().timing_events(["source"]).equals(events.select(["source"]))
    assert dataset.metadata["tables"]["timing_events"]["rows"] == 6
    dataset.metadata["warnings"].clear()
    assert dataset.metadata["warnings"] == ["模拟数据"]
    with pytest.raises(DatasetError, match="Unknown columns"):
        dataset.flights(["no_such_column"])
    with pytest.raises(FileExistsError):
        write_dataset(snapshot, info=INFO, flights=flights, timing_events=events)
    dataset.validate()


@pytest.mark.parametrize("version", ["2.0.0", "1", "1.0.-1", None])
def test_version(snapshot: Path, version: str | None):
    data = open_dataset(snapshot).metadata
    (snapshot / "manifest.json").write_text(json.dumps({**data, "schema_version": version}))
    with pytest.raises(DatasetError, match="manifest"):
        open_dataset(snapshot)


def test_detect_corruption(snapshot: Path):
    file = snapshot / "flights.parquet"
    with file.open("r+b") as stream:
        stream.write(b"XXXX")
    with pytest.raises(DatasetError, match="SHA-256"):
        open_dataset(snapshot).validate()


def test_missing_events_does_not_force_scan_on_open(snapshot: Path):
    (snapshot / "timing_events.parquet").unlink()
    dataset = open_dataset(snapshot)
    assert len(dataset.flights(["airport"])) == 2
    with pytest.raises(DatasetError, match="timing_events"):
        dataset.validate()


def test_mixed_directions_and_missing_event(tmp_path: Path):
    flights, events = _tables()
    departure = flights.to_pylist()[1]
    key = flight_key("ZBAA", "departure", departure["flight_id"])
    departure.update(flight_key=key, movement="departure", atot=NOW, atot_source="reported")
    details = [
        dict(
            flight_key=key,
            event=name,
            evidence_present=name == "atot",
            event_at=departure[name],
            source=departure[name + "_source"],
        )
        for name in DEPARTURE_EVENTS
    ]
    combined = pa.concat_tables([flights, pa.Table.from_pylist([departure], schema=FLIGHTS_SCHEMA)])
    mixed = pa.concat_tables([pa.Table.from_pylist(details, schema=TIMING_EVENTS_SCHEMA), events])
    dataset = write_dataset(tmp_path / "valid", info=INFO, flights=combined, timing_events=mixed)
    assert dataset.evidence().timing_events().equals(mixed)
    with pytest.raises(DatasetError, match="three timing events"):
        write_dataset(
            tmp_path / "missing", info=INFO, flights=combined, timing_events=mixed.slice(1)
        )
    departure["taxi_in_s"] = 42
    bad = pa.Table.from_pylist([departure], schema=FLIGHTS_SCHEMA)
    with pytest.raises(DatasetError, match="taxi_in_s"):
        write_dataset(tmp_path / "wrong", info=INFO, flights=bad, timing_events=mixed.slice(0, 3))


@pytest.mark.parametrize(
    "section,key,value,error",
    [
        ("airport", "timezone", "Invalid/Zone", "timezone"),
        ("airport", "graph_id", "other", "timing_graph_matches"),
        ("quality_summary", "arrival_count", 1000000, "arrival_count"),
        ("quality_summary", "departure_count", 1, "departure_count"),
        ("quality_summary", "aldt_source.reported", 0, "aldt_source"),
        ("quality_summary", "aibt_source.invented", 1, "aibt_source"),
        ("quality_summary", "events_without_evidence", 0, "events_without_evidence"),
    ],
)
def test_manifest_only_changes(snapshot: Path, section: str, key: str, value: object, error: str):
    path = snapshot / "manifest.json"
    data = json.loads(path.read_text("utf-8"))
    data[section][key] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(DatasetError, match=error):
        open_dataset(snapshot).validate()


@pytest.mark.parametrize("flag", ["timing_source_matches", "timing_graph_matches"])
def test_version_flags_preserve_unknown(tmp_path: Path, flag: str):
    flights, events = _tables()
    for flags in ([False, None], [True, False], [None, None]):
        bad = flights.set_column(
            flights.schema.get_field_index(flag), flag, pa.array(flags, type=pa.bool_())
        )
        with pytest.raises(DatasetError, match=flag):
            write_dataset(tmp_path / "bad", info=INFO, flights=bad, timing_events=events)
        assert not (tmp_path / "bad").exists()


def test_manifest(snapshot: Path):
    file = snapshot / "manifest.json"
    data = open_dataset(snapshot).metadata
    data["schema_version"] = "1.1.0"
    data["tables"]["flights"]["rows"] = 0
    file.write_text(json.dumps(data))
    with pytest.raises(DatasetError, match="Row count"):
        open_dataset(snapshot).validate()
    data["tables"]["flights"]["file"] = "../flights.parquet"
    file.write_text(json.dumps(data))
    with pytest.raises(DatasetError, match="file"):
        open_dataset(snapshot)


@pytest.mark.parametrize(
    "column,value,message",
    [
        ("event", "aldt", "duplicate"),
        ("flight_key", "unknown", "Unknown"),
        ("source", "missing", "Unexpected"),
        ("event_at", NOW, "Inconsistent"),
        ("event", None, "Null"),
        ("reasons", [None], "Null list"),
    ],
)
def test_invalid_events_not_published(tmp_path: Path, column: str, value: object, message: str):
    flights, events = _tables()
    records = events.to_pylist()
    records[0][column] = value
    events = pa.Table.from_pylist(records, schema=TIMING_EVENTS_SCHEMA)
    with pytest.raises(DatasetError, match=message):
        write_dataset(tmp_path / "v", info=INFO, flights=flights, timing_events=events)
    assert not list(tmp_path.iterdir())


def test_invalid_flights(tmp_path: Path):
    flights, events = _tables()
    for table, message in [
        (flights.drop(["flight_number"]), "flight_number"),
        (flights.take([0, 0]), "Duplicate"),
        (flights.set_column(0, "flight_key", pa.array([0, 1])), "flight_key"),
    ]:
        with pytest.raises(DatasetError, match=message):
            write_dataset(tmp_path / "v", info=INFO, flights=table, timing_events=events)
    assert not list(tmp_path.iterdir())
