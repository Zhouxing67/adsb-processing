"""Local immutable airport snapshots. Opening only reads the manifest."""

import hashlib
import json
from collections.abc import Sequence
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from .manifest import SCHEMA_VERSION, DatasetError, DatasetInfo, Manifest, TableFile, read_manifest
from .schema import FLIGHTS_SCHEMA, TIMING_EVENTS_SCHEMA
from .validation import check_columns, check_metadata, check_relations, check_schema


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _read(path: Path, schema: pa.Schema, columns: Sequence[str] | None) -> pa.Table:
    if path.is_symlink():
        raise DatasetError(f"Expected a local file: {path.name}")
    with pq.ParquetFile(path) as parquet:
        actual = parquet.schema_arrow
        check_schema(actual, schema, allow_extra=True)
        if columns is not None:
            if isinstance(columns, str) or len(set(columns)) != len(columns):
                raise DatasetError("Expected a sequence of distinct column names")
            missing = set(columns) - set(actual.names)
            if missing:
                raise DatasetError(f"Unknown columns: {sorted(missing)}")
        return parquet.read(columns=None if columns is None else list(columns))


class Evidence:
    def __init__(self, root: Path):
        self._root = root

    def timing_events(self, columns: Sequence[str] | None = None) -> pa.Table:
        return _read(self._root / "timing_events.parquet", TIMING_EVENTS_SCHEMA, columns)


class ResearchDataset:
    def __init__(self, root: Path):
        self._root = root
        self._manifest = read_manifest(root / "manifest.json")

    @property
    def metadata(self) -> Manifest:
        return deepcopy(self._manifest)

    def flights(self, columns: Sequence[str] | None = None) -> pa.Table:
        return _read(self._root / "flights.parquet", FLIGHTS_SCHEMA, columns)

    def evidence(self) -> Evidence:
        return Evidence(self._root)

    def validate(self) -> None:
        """Check files against the opened manifest, then validate both tables together."""
        if read_manifest(self._root / "manifest.json") != self._manifest:
            raise DatasetError("Manifest changed after opening")
        tables = self._manifest["tables"]
        for entry in (tables["flights"], tables["timing_events"]):
            path = self._root / entry["file"]
            if path.is_symlink() or not path.is_file():
                raise DatasetError(f"Missing local file: {path.name}")
            if path.stat().st_size != entry["size_bytes"] or _digest(path) != entry["sha256"]:
                raise DatasetError(f"Size or SHA-256 mismatch: {path.name}")
        flights = self.flights()
        events = self.evidence().timing_events()
        for table, entry in ((flights, tables["flights"]), (events, tables["timing_events"])):
            if len(table) != entry["rows"]:
                raise DatasetError(f"Row count mismatch: {entry['file']}")
            check_columns(table)
        check_relations(flights, events, self._manifest["airport"]["icao"])
        check_metadata(flights, events, self._manifest)


def open_dataset(path: str | Path) -> ResearchDataset:
    return ResearchDataset(Path(path).resolve())


def _write(path: Path, table: pa.Table, schema: pa.Schema) -> TableFile:
    check_schema(table.schema, schema, allow_extra=False)
    check_columns(table)
    pq.write_table(table, path, compression="zstd")
    return {
        "file": path.name,
        "rows": len(table),
        "size_bytes": path.stat().st_size,
        "sha256": _digest(path),
    }


def write_dataset(
    path: str | Path, *, info: DatasetInfo, flights: pa.Table, timing_events: pa.Table
) -> ResearchDataset:
    """Publish a new directory only after validating its serialized contents."""
    target = Path(path).absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix=".research-") as tmp:
        root = Path(tmp)
        manifest: Manifest = {
            **info,
            "contract": "airport-surface",
            "schema_version": SCHEMA_VERSION,
            "tables": {
                "flights": _write(root / "flights.parquet", flights, FLIGHTS_SCHEMA),
                "timing_events": _write(
                    root / "timing_events.parquet", timing_events, TIMING_EVENTS_SCHEMA
                ),
            },
        }
        (root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        open_dataset(root).validate()
        root.rename(target)
    return open_dataset(target)
