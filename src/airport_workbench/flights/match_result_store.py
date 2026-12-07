"""Two-tier match result store: PostgreSQL as source of truth + in-flight memory overlay."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from airport_surface import AirportGraph
from flight.match_result_repository import (
    FlightMatchResultRecord,
    FlightMatchResultRepository,
)
from path_map import MatchOutcome, Path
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
            "elapsed_seconds": self.elapsed_seconds,
            "task_id": self.task_id,
            "updated_at": self.updated_at,
            "has_path": self.path is not None and self.status == "success",
        }

    def apply_outcome(self, outcome: MatchOutcome, updated_at: str) -> None:
        self.status = outcome.status
        self.path = outcome.path
        self.stand_ref = outcome.stand_ref
        self.runway_ref = outcome.runway_ref
        self.error = outcome.reason
        self.error_kind = outcome.error_kind
        self.failure_type = outcome.failure_type
        self.elapsed_seconds = outcome.elapsed_seconds
        self.updated_at = updated_at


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
    return {
        "flight_key": flight_key,
        "graph_id": record.graph_id,
        "config": dict(record.config),
        "status": record.status,
        "error": record.reason,
        "error_kind": record.error_kind,
        "failure_type": record.failure_type,
        "elapsed_seconds": elapsed,
        "task_id": None,
        "updated_at": record.updated_at.isoformat() if record.updated_at is not None else None,
        "has_path": (
            has_path
            if has_path is not None
            else bool(record.edges_json) and record.status == "success"
        ),
    }


def _record_to_item(
    flight_key: str,
    record: FlightMatchResultRecord,
    airport_graph: AirportGraph,
) -> MatchResultItem:
    path: Path | None = None
    if record.status == "success" and record.edges_json:
        edges = deserialize_edges(record.edges_json)
        if edges:
            path = Path(airport_graph, edges, validate=False)
    return MatchResultItem(
        flight_key=flight_key,
        graph_id=record.graph_id,
        config=dict(record.config),
        status=record.status,
        path=path,
        stand_ref=record.stand_ref,
        runway_ref=record.runway_ref,
        error=record.reason,
        error_kind=record.error_kind,
        failure_type=record.failure_type,
        elapsed_seconds=record.elapsed_seconds,
        task_id=None,
        updated_at=record.updated_at.isoformat() if record.updated_at is not None else None,
    )


class MatchResultStore:
    """Read match results from PostgreSQL, overlaid with in-flight (queued/matching) items."""

    def __init__(
        self,
        *,
        graph_id: str,
        airport_graph: AirportGraph,
        lock: Any,
        repository: FlightMatchResultRepository | None = None,
    ) -> None:
        self.graph_id = graph_id
        self.airport_graph = airport_graph
        self.lock = lock
        self.repository = repository
        self.active: dict[str, MatchResultItem] = {}

    # ------------------------------------------------------------------
    # Queries (in-flight overlay -> PostgreSQL)
    # ------------------------------------------------------------------

    def _split_active_hits(
        self, flight_keys: Sequence[str]
    ) -> tuple[dict[str, MatchResultItem], list[str]]:
        unique_keys = list(dict.fromkeys(flight_keys))
        hits: dict[str, MatchResultItem] = {}
        missing: list[str] = []
        with self.lock:
            for key in unique_keys:
                item = self.active.get(key)
                if item is not None:
                    hits[key] = item
                else:
                    missing.append(key)
        return hits, missing

    def _fetch_db_records(self, keys: Sequence[str]) -> dict[str, FlightMatchResultRecord]:
        if not keys or self.repository is None:
            return {}
        return self.repository.get_by_keys(self.graph_id, keys)

    def get_result(self, flight_key: str) -> MatchResultItem | None:
        with self.lock:
            item = self.active.get(flight_key)
            if item is not None:
                return item
        record = self._fetch_db_records([flight_key]).get(flight_key)
        return _record_to_item(flight_key, record, self.airport_graph) if record else None

    def compact_results_batch(
        self, flight_keys: Sequence[str]
    ) -> dict[str, CompactResultEntry]:
        """Batch-load public summaries and raw edge tuples without constructing Path objects."""
        active_hits, missing = self._split_active_hits(flight_keys)
        output: dict[str, CompactResultEntry] = {
            key: (item.public(), None) for key, item in active_hits.items()
        }
        for key, record in self._fetch_db_records(missing).items():
            edges = _parse_record_edges(record)
            public = _record_to_public(key, record, has_path=bool(edges), round_elapsed=True)
            output[key] = (public, edges)
        return output

    def result_public(self, flight_key: str) -> dict[str, Any]:
        return self.results_public_batch([flight_key])[flight_key]

    def results_public_batch(self, flight_keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        active_hits, missing = self._split_active_hits(flight_keys)
        output: dict[str, dict[str, Any]] = {
            key: item.public() for key, item in active_hits.items()
        }
        stored = self._fetch_db_records(missing)
        for key in missing:
            record = stored.get(key)
            output[key] = (
                _record_to_public(key, record)
                if record is not None
                else MatchResultItem(key).public()
            )
        return output

    def in_flight_statuses(self) -> dict[str, str]:
        with self.lock:
            return {key: item.status for key, item in self.active.items()}

    def in_flight_public_batch(self, flight_keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        """Return public match dicts for keys currently in flight (no DB queries)."""
        output: dict[str, dict[str, Any]] = {}
        with self.lock:
            for key in flight_keys:
                item = self.active.get(key)
                if item is not None:
                    output[key] = item.public()
        return output

    def is_active(self, flight_key: str) -> bool:
        with self.lock:
            return flight_key in self.active

    # ------------------------------------------------------------------
    # In-flight lifecycle transitions (callers hold self.lock)
    # ------------------------------------------------------------------

    def is_running_locked(self, key: str) -> bool:
        item = self.active.get(key)
        return item is not None and item.status in {"queued", "matching"}

    def enqueue_locked(
        self,
        key: str,
        task_id: str,
        config: dict[str, Any],
        now: str,
    ) -> MatchResultItem:
        item = MatchResultItem(
            flight_key=key,
            graph_id=self.graph_id,
            config=config,
            status="queued",
            task_id=task_id,
            updated_at=now,
        )
        self.active[key] = item
        return item

    def active_keys_for_task_locked(self, keys: Sequence[str], task_id: str) -> list[str]:
        return [
            key
            for key in keys
            if (active := self.active.get(key)) is not None and active.task_id == task_id
        ]

    def begin_matching_locked(
        self, key: str, task_id: str, now: str
    ) -> MatchResultItem | None:
        item = self.active.get(key)
        if item is None or item.task_id != task_id:
            return None
        item.status = "matching"
        item.updated_at = now
        return item

    def apply_outcome_locked(
        self, task_id: str, outcome: MatchOutcome, now: str
    ) -> MatchResultItem | None:
        item = self.active.get(outcome.key)
        if item is None or item.task_id != task_id:
            return None
        item.apply_outcome(outcome, now)
        return item

    def release_active_locked(self, key: str, item: MatchResultItem) -> None:
        if self.active.get(key) is item:
            del self.active[key]

    def fail_pending_locked(
        self, keys: Sequence[str], task_id: str, error: str, now: str
    ) -> list[MatchResultItem]:
        failed: list[MatchResultItem] = []
        for key in keys:
            item = self.active.get(key)
            if (
                item is not None
                and item.task_id == task_id
                and item.status in {"queued", "matching"}
            ):
                item.status = "failed"
                item.error = error
                item.error_kind = "system"
                item.failure_type = "system"
                item.updated_at = now
                failed.append(item)
        return failed
