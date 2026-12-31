"""Validate a snapshot without using input order or excluding low quality flights."""

from typing import Any, cast

import pyarrow as pa
import pyarrow.compute as compute

from .manifest import DatasetError, Manifest
from .quality import quality_summary
from .schema import ARRIVAL_EVENTS, DEPARTURE_EVENTS, Movement, flight_key

# PyArrow registers compute kernels dynamically on import.
pc: Any = compute


def check_schema(actual: pa.Schema, expected: pa.Schema, *, allow_extra: bool) -> None:
    if len(set(actual.names)) != len(actual):
        raise DatasetError("Duplicate columns")
    for field in expected:
        if field.name not in actual.names or not actual.field(field.name).equals(field):
            raise DatasetError(f"Missing or incompatible field: {field.name}")
    for field in actual:
        if field.name not in expected.names and not (allow_extra and field.nullable):
            raise DatasetError(f"Unexpected field: {field.name}")


def check_columns(table: pa.Table) -> None:
    table.validate(full=True)
    for field, column in zip(table.schema, table.columns, strict=True):
        if not field.nullable and column.null_count:
            raise DatasetError(f"Null in required field: {field.name}")
        if pa.types.is_list(field.type) and not field.type.value_field.nullable:
            if pc.list_flatten(column).null_count:
                raise DatasetError(f"Null list item: {field.name}")


def _require_empty(table: pa.Table, names: list[str]) -> None:
    for name in names:
        if table[name].null_count != len(table):
            raise DatasetError(f"Unexpected value in {name}")


def check_metadata(flights: pa.Table, events: pa.Table, manifest: Manifest) -> None:
    # Arrow equality propagates nulls just like PostgreSQL '='.
    for flag, left, right in (
        ("timing_graph_matches", "timing_graph_id", manifest["airport"]["graph_id"]),
        ("timing_source_matches", "timing_source_updated_at", flights["source_updated_at"]),
    ):
        if not flights[flag].equals(pc.equal(flights[left], right)):
            raise DatasetError(f"Inconsistent {flag}")
    actual = quality_summary(flights, events)
    prefixes = tuple(f"{name}_source." for name in ARRIVAL_EVENTS + DEPARTURE_EVENTS)
    for key, count in manifest["quality_summary"].items():
        if key in actual or key in ("arrival_count", "departure_count") or key.startswith(prefixes):
            if actual.get(key, 0) != count:
                raise DatasetError(f"Inconsistent quality_summary.{key}")


def check_relations(flights: pa.Table, events: pa.Table, airport: str) -> None:
    if pc.count_distinct(flights["flight_key"]).as_py() != len(flights):
        raise DatasetError("Duplicate flight_key")
    if pc.any(pc.not_equal(flights["airport"], airport)).as_py():
        raise DatasetError("Airport differs from manifest")
    for key, movement, identifier in zip(
        flights["flight_key"], flights["movement"], flights["flight_id"], strict=True
    ):
        direction = movement.as_py()
        if direction not in ("arrival", "departure"):
            raise DatasetError(f"Invalid movement for {key}")
        if key.as_py() != flight_key(airport, cast(Movement, direction), identifier.as_py()):
            raise DatasetError(f"Inconsistent flight_key: {key}")

    if len(events) != 3 * len(flights):
        raise DatasetError("Expected three timing events per flight")
    _require_empty(
        events.filter(pc.invert(events["evidence_present"])),
        ["source", "method", "confidence", "lower_at", "upper_at", "reasons"],
    )
    for direction, applicable, opposite, unused in (
        ("arrival", ARRIVAL_EVENTS, DEPARTURE_EVENTS, "taxi_out_s"),
        ("departure", DEPARTURE_EVENTS, ARRIVAL_EVENTS, "taxi_in_s"),
    ):
        group = flights.filter(pc.equal(flights["movement"], direction))
        _require_empty(
            group,
            [unused]
            + [event + suffix for event in opposite for suffix in ("", "_source", "_confidence")],
        )
        for event in applicable:
            details = events.filter(pc.equal(events["event"], event))
            keys = details["flight_key"]
            # Equal cardinality, uniqueness and membership imply exact key coverage.
            if len(details) != len(group) or pc.count_distinct(keys).as_py() != len(group):
                raise DatasetError(f"Missing or duplicate {event} events")
            positions = pc.index_in(keys, value_set=group["flight_key"])
            if positions.null_count:
                raise DatasetError(f"Unknown or wrong-direction flight for {event}")
            for suffix, name in (
                ("", "event_at"),
                ("_source", "source"),
                ("_confidence", "confidence"),
            ):
                if not group[event + suffix].take(positions).equals(details[name]):
                    raise DatasetError(f"Inconsistent {event} {name}")
