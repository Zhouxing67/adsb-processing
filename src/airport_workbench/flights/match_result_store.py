"""PostgreSQL match result queries and serialization."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from airport_surface import AirportGraph
from flight.match_results import (
    FlightMatchResultRecord,
    FlightMatchResultRepository,
)
from path_map import Path
from route_library import deserialize_edges

type CompactResultEntry = tuple[dict[str, Any], list[tuple[str, str, int]] | None]


@dataclass(slots=True)
class MatchResultItem:
    """Representation of a flight's match state and optional matched path."""

    flight_key: str
    graph_id: str | None = None
    config: dict[str, Any] = field(default_factory=dict)
    status: str = "unmatched"
    path: Path | None = None
    stand_ref: str | None = None
    runway_ref: str | None = None
    error: str | None = None
    error_kind: str | None = None
    failure_type: str | None = None
    diagnostics: dict[str, Any] | None = None
    elapsed_seconds: float = 0.0
    task_id: str | None = None
    updated_at: str | None = None

    def public(self) -> dict[str, Any]:
        return {
            "flight_key": self.flight_key,
            "graph_id": self.graph_id,
            "config": dict(self.config),
            "status": self.status,
            "error": self.error,
            "error_kind": self.error_kind,
            "failure_type": self.failure_type,
            "diagnostics": self.diagnostics,
            "elapsed_seconds": self.elapsed_seconds,
            "task_id": self.task_id,
            "updated_at": self.updated_at,
            "has_path": self.path is not None and self.status == "success",
        }


def _parse_record_edges(record: FlightMatchResultRecord) -> list[tuple[str, str, int]] | None:
    if record.status != "success" or not record.edges_json:
        return None
    try:
        raw = json.loads(record.edges_json)
        return [(str(e[0]), str(e[1]), int(e[2])) for e in raw]
    except (ValueError, TypeError, IndexError):
        return None


def _record_to_public(
    flight_key: str,
    record: FlightMatchResultRecord,
    *,
    has_path: bool | None = None,
    round_elapsed: bool = False,
) -> dict[str, Any]:
    elapsed = round(record.elapsed_seconds, 3) if round_elapsed else record.elapsed_seconds
    result = _record_summary(flight_key, record).public()
    result.update(
        elapsed_seconds=elapsed,
        has_path=(
            has_path
            if has_path is not None
            else bool(record.edges_json) and record.status == "success"
        ),
    )
    return result


def _record_summary(flight_key: str, record: FlightMatchResultRecord) -> MatchResultItem:
    return MatchResultItem(
        flight_key=flight_key,
        graph_id=record.graph_id,
        config=dict(record.config),
        status=record.status,
        stand_ref=record.stand_ref,
        runway_ref=record.runway_ref,
        error=record.reason,
        error_kind=record.error_kind,
        failure_type=record.failure_type,
        diagnostics=record.diagnostics,
        elapsed_seconds=record.elapsed_seconds,
        task_id=None,
        updated_at=record.updated_at.isoformat() if record.updated_at is not None else None,
    )


def _record_to_item(
    flight_key: str, record: FlightMatchResultRecord, airport_graph: AirportGraph
) -> MatchResultItem:
    item = _record_summary(flight_key, record)
    if record.status == "success" and record.edges_json:
        edges = deserialize_edges(record.edges_json)
        if edges:
            item.path = Path(airport_graph, edges, validate=False)
    return item


class MatchResultStore:
    """Read match results exclusively from PostgreSQL."""

    def __init__(
        self,
        *,
        graph_id: str,
        airport_graph: AirportGraph,
        repository: FlightMatchResultRepository,
    ) -> None:
        self.graph_id = graph_id
        self.airport_graph = airport_graph
        self.repository = repository

    def get_result(self, flight_key: str) -> MatchResultItem | None:
        record = self.repository.get_by_keys(self.graph_id, [flight_key]).get(flight_key)
        return _record_to_item(flight_key, record, self.airport_graph) if record else None

    def compact_results_batch(self, flight_keys: Sequence[str]) -> dict[str, CompactResultEntry]:
        output: dict[str, CompactResultEntry] = {}
        for key, record in self.repository.get_by_keys(self.graph_id, flight_keys).items():
            edges = _parse_record_edges(record)
            public = _record_to_public(key, record, has_path=bool(edges), round_elapsed=True)
            output[key] = (public, edges)
        return output

    def result_public(self, flight_key: str) -> dict[str, Any]:
        return self.results_public_batch([flight_key])[flight_key]

    def results_public_batch(self, flight_keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        stored = self.repository.get_by_keys(self.graph_id, flight_keys)
        return {
            key: (
                _record_to_public(key, stored[key])
                if key in stored
                else MatchResultItem(key).public()
            )
            for key in flight_keys
        }
