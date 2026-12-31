"""JSON-compatible shape of a published airport-surface manifest."""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, TypedDict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SCHEMA_VERSION = "1.0.0"


class TableFile(TypedDict):
    file: str
    rows: int
    size_bytes: int
    sha256: str


class Tables(TypedDict):
    flights: TableFile
    timing_events: TableFile


class Airport(TypedDict):
    icao: str
    name: str
    timezone: str
    graph_id: str


class Producer(TypedDict):
    name: str
    version: str
    git_commit: str | None
    git_dirty: bool | None


class IngestBatch(TypedDict):
    source_month: str
    source_file: str
    imported_at: str


class Source(TypedDict):
    snapshot_at: str
    selection: Literal["all_airport_flights"]
    ingest_batches: list[IngestBatch] | None


class SurfaceBuild(TypedDict):
    reference_algorithm: str | None
    inference_algorithm: str | None
    stale: bool
    stale_reason: str | None
    inference_released: bool


class DatasetInfo(TypedDict):
    dataset_id: str
    created_at: str
    airport: Airport
    producer: Producer
    source: Source
    surface_build: SurfaceBuild | None
    quality_summary: dict[str, int]
    warnings: list[str]


class Manifest(DatasetInfo):
    contract: Literal["airport-surface"]
    schema_version: str
    tables: Tables


class DatasetError(ValueError):
    """The snapshot does not satisfy the public dataset contract."""


def _timestamp(value: str) -> None:
    if datetime.fromisoformat(value).utcoffset() != timedelta(0):
        raise DatasetError(f"Expected UTC timestamp: {value!r}")


def _strings(*values: str | None, optional: bool = False) -> None:
    for value in values:
        if optional and value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            raise DatasetError(f"Expected nonempty string: {value!r}")


def _check_manifest(data: Manifest) -> None:
    if data["contract"] != "airport-surface" or not re.fullmatch(
        r"1\.(0|[1-9]\d*)\.(0|[1-9]\d*)", data["schema_version"]
    ):
        raise DatasetError("Unsupported contract or schema_version")
    airport = data["airport"]
    if not re.fullmatch("[A-Z]{4}", airport["icao"]):
        raise DatasetError("Invalid airport.icao")
    _strings(data["dataset_id"], airport["name"], airport["timezone"], airport["graph_id"])
    try:
        ZoneInfo(airport["timezone"])
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DatasetError("Invalid airport.timezone") from exc
    _timestamp(data["created_at"])
    producer = data["producer"]
    _strings(producer["name"], producer["version"])
    _strings(producer["git_commit"], optional=True)
    if producer["git_dirty"] is not None and type(producer["git_dirty"]) is not bool:
        raise DatasetError("Invalid git_dirty")
    source = data["source"]
    _timestamp(source["snapshot_at"])
    if source["selection"] != "all_airport_flights":
        raise DatasetError("Invalid source.selection")
    batches = source["ingest_batches"]
    if batches is not None:
        if not isinstance(batches, list):
            raise DatasetError("Invalid ingest_batches")
        for batch in batches:
            _strings(batch["source_month"], batch["source_file"])
            _timestamp(batch["imported_at"])
    build = data["surface_build"]
    if build is not None:
        _strings(
            build["reference_algorithm"],
            build["inference_algorithm"],
            build["stale_reason"],
            optional=True,
        )
        if type(build["stale"]) is not bool or type(build["inference_released"]) is not bool:
            raise DatasetError("Invalid surface_build flags")
    if not isinstance(data["warnings"], list):
        raise DatasetError("Invalid warnings")
    _strings(*data["warnings"])
    counts = list(data["quality_summary"].values())
    for name, table in (
        ("flights", data["tables"]["flights"]),
        ("timing_events", data["tables"]["timing_events"]),
    ):
        if table["file"] != f"{name}.parquet":
            raise DatasetError(f"Invalid {name} file")
        if not re.fullmatch("[0-9a-f]{64}", table["sha256"]):
            raise DatasetError(f"Invalid {name} sha256")
        counts.extend([table["rows"], table["size_bytes"]])
    if any(type(n) is not int or n < 0 for n in counts):
        raise DatasetError("Invalid count or size")


def read_manifest(path: Path) -> Manifest:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        _check_manifest(data)
        return data
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise DatasetError(f"Invalid manifest.json: {exc}") from exc
