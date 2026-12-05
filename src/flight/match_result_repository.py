"""PostgreSQL persistence for flight matching results (public.flight_match_results)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from db import PostgresConnection

FLIGHT_MATCH_RESULTS_TABLE = "public.flight_match_results"
BATCH_UPSERT_SIZE = 500
_FLIGHT_KEY_SQL = "public.flight_key_for(movement, flight_id)"

_SELECT_COLUMNS = """
    graph_id,
    movement,
    flight_id,
    status,
    failure_type,
    error_kind,
    reason,
    stand_ref,
    runway_ref,
    edges_json,
    edge_count,
    total_length_m,
    observation_count,
    elapsed_seconds,
    source,
    config_json,
    match_source,
    coverage_ratio,
    max_gap_m,
    updated_at
"""


@dataclass(frozen=True, slots=True)
class FlightMatchResultRecord:
    """One persisted match outcome for (graph_id, movement, flight_id)."""

    graph_id: str
    movement: str
    flight_id: str
    status: str
    failure_type: str | None = None
    error_kind: str | None = None
    reason: str | None = None
    stand_ref: str | None = None
    runway_ref: str | None = None
    edges_json: str | None = None
    edge_count: int | None = None
    total_length_m: float | None = None
    observation_count: int | None = None
    elapsed_seconds: float = 0.0
    source: str = "batch"
    config: Mapping[str, Any] = field(default_factory=dict)
    match_source: str | None = None
    coverage_ratio: float | None = None
    max_gap_m: float | None = None
    updated_at: datetime | None = None


def _row_to_record(row: tuple[Any, ...]) -> FlightMatchResultRecord:
    (
        graph_id,
        movement,
        flight_id,
        status,
        failure_type,
        error_kind,
        reason,
        stand_ref,
        runway_ref,
        edges_json,
        edge_count,
        total_length_m,
        observation_count,
        elapsed_seconds,
        source,
        config_json,
        match_source,
        coverage_ratio,
        max_gap_m,
        updated_at,
    ) = row
    config = dict(config_json) if isinstance(config_json, Mapping) else {}
    return FlightMatchResultRecord(
        graph_id=str(graph_id),
        movement=str(movement),
        flight_id=str(flight_id),
        status=str(status),
        failure_type=str(failure_type) if failure_type is not None else None,
        error_kind=str(error_kind) if error_kind is not None else None,
        reason=str(reason) if reason is not None else None,
        stand_ref=str(stand_ref) if stand_ref is not None else None,
        runway_ref=str(runway_ref) if runway_ref is not None else None,
        edges_json=str(edges_json) if edges_json is not None else None,
        edge_count=int(edge_count) if edge_count is not None else None,
        total_length_m=float(total_length_m) if total_length_m is not None else None,
        observation_count=int(observation_count) if observation_count is not None else None,
        elapsed_seconds=float(elapsed_seconds or 0.0),
        source=str(source),
        config=config,
        match_source=str(match_source) if match_source is not None else None,
        coverage_ratio=float(coverage_ratio) if coverage_ratio is not None else None,
        max_gap_m=float(max_gap_m) if max_gap_m is not None else None,
        updated_at=updated_at,
    )


class FlightMatchResultRepository:
    """Shared PostgreSQL store for batch and workbench flight match outcomes."""

    def __init__(self, database: PostgresConnection) -> None:
        self._database = database

    def upsert_many(self, records: Sequence[FlightMatchResultRecord]) -> int:
        """Atomically upsert match results by (graph_id, movement, flight_id)."""
        if not records:
            return 0
        # Keep the latest record per primary key so ON CONFLICT DO UPDATE never hits duplicates
        # within the same UNNEST statement.
        deduped = list(
            {(item.graph_id, item.movement, item.flight_id): item for item in records}.values()
        )
        now = datetime.now(timezone.utc)
        with self._database.connection(write=True) as connection:
            for offset in range(0, len(deduped), BATCH_UPSERT_SIZE):
                chunk = deduped[offset : offset + BATCH_UPSERT_SIZE]
                connection.execute(
                    f"""
                    INSERT INTO {FLIGHT_MATCH_RESULTS_TABLE} (
                        graph_id, movement, flight_id, status,
                        failure_type, error_kind, reason,
                        stand_ref, runway_ref,
                        edges_json, edge_count, total_length_m,
                        observation_count, elapsed_seconds,
                        source, config_json,
                        match_source, coverage_ratio, max_gap_m,
                        updated_at
                    )
                    SELECT
                        u.graph_id, u.movement, u.flight_id, u.status,
                        u.failure_type, u.error_kind, u.reason,
                        u.stand_ref, u.runway_ref,
                        u.edges_json, u.edge_count, u.total_length_m,
                        u.observation_count, u.elapsed_seconds,
                        u.source, u.config_json::jsonb,
                        u.match_source, u.coverage_ratio, u.max_gap_m,
                        u.updated_at
                    FROM UNNEST(
                        CAST(:graph_ids AS TEXT[]),
                        CAST(:movements AS TEXT[]),
                        CAST(:flight_ids AS TEXT[]),
                        CAST(:statuses AS TEXT[]),
                        CAST(:failure_types AS TEXT[]),
                        CAST(:error_kinds AS TEXT[]),
                        CAST(:reasons AS TEXT[]),
                        CAST(:stand_refs AS TEXT[]),
                        CAST(:runway_refs AS TEXT[]),
                        CAST(:edges_jsons AS TEXT[]),
                        CAST(:edge_counts AS INTEGER[]),
                        CAST(:total_lengths AS DOUBLE PRECISION[]),
                        CAST(:observation_counts AS INTEGER[]),
                        CAST(:elapsed_seconds AS DOUBLE PRECISION[]),
                        CAST(:sources AS TEXT[]),
                        CAST(:config_jsons AS TEXT[]),
                        CAST(:match_sources AS TEXT[]),
                        CAST(:coverage_ratios AS DOUBLE PRECISION[]),
                        CAST(:max_gaps AS DOUBLE PRECISION[]),
                        CAST(:updated_ats AS TIMESTAMPTZ[])
                    ) AS u(
                        graph_id, movement, flight_id, status,
                        failure_type, error_kind, reason,
                        stand_ref, runway_ref,
                        edges_json, edge_count, total_length_m,
                        observation_count, elapsed_seconds,
                        source, config_json,
                        match_source, coverage_ratio, max_gap_m,
                        updated_at
                    )
                    ON CONFLICT (graph_id, movement, flight_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        failure_type = EXCLUDED.failure_type,
                        error_kind = EXCLUDED.error_kind,
                        reason = EXCLUDED.reason,
                        stand_ref = EXCLUDED.stand_ref,
                        runway_ref = EXCLUDED.runway_ref,
                        edges_json = EXCLUDED.edges_json,
                        edge_count = EXCLUDED.edge_count,
                        total_length_m = EXCLUDED.total_length_m,
                        observation_count = EXCLUDED.observation_count,
                        elapsed_seconds = EXCLUDED.elapsed_seconds,
                        source = EXCLUDED.source,
                        config_json = EXCLUDED.config_json,
                        match_source = EXCLUDED.match_source,
                        coverage_ratio = EXCLUDED.coverage_ratio,
                        max_gap_m = EXCLUDED.max_gap_m,
                        updated_at = EXCLUDED.updated_at
                    """,
                    {
                        "graph_ids": [item.graph_id for item in chunk],
                        "movements": [item.movement for item in chunk],
                        "flight_ids": [item.flight_id for item in chunk],
                        "statuses": [item.status for item in chunk],
                        "failure_types": [item.failure_type for item in chunk],
                        "error_kinds": [item.error_kind for item in chunk],
                        "reasons": [item.reason for item in chunk],
                        "stand_refs": [item.stand_ref for item in chunk],
                        "runway_refs": [item.runway_ref for item in chunk],
                        "edges_jsons": [item.edges_json for item in chunk],
                        "edge_counts": [item.edge_count for item in chunk],
                        "total_lengths": [item.total_length_m for item in chunk],
                        "observation_counts": [item.observation_count for item in chunk],
                        "elapsed_seconds": [float(item.elapsed_seconds) for item in chunk],
                        "sources": [item.source for item in chunk],
                        "config_jsons": [
                            json.dumps(dict(item.config), ensure_ascii=False, separators=(",", ":"))
                            for item in chunk
                        ],
                        "match_sources": [item.match_source for item in chunk],
                        "coverage_ratios": [item.coverage_ratio for item in chunk],
                        "max_gaps": [item.max_gap_m for item in chunk],
                        "updated_ats": [item.updated_at or now for item in chunk],
                    },
                )
        return len(deduped)

    def list_for_graph(
        self,
        graph_id: str,
        *,
        status: str | None = None,
    ) -> list[FlightMatchResultRecord]:
        clauses = ["graph_id = :graph_id"]
        params: dict[str, Any] = {"graph_id": graph_id}
        if status is not None:
            clauses.append("status = :status")
            params["status"] = status
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                FROM {FLIGHT_MATCH_RESULTS_TABLE}
                WHERE {' AND '.join(clauses)}
                ORDER BY movement, flight_id
                """,
                params,
            ).fetchall()
        return [_row_to_record(tuple(row)) for row in rows]

    def list_succeeded(self, graph_id: str) -> list[FlightMatchResultRecord]:
        """Return all successful match records for ``graph_id``."""
        return self.list_for_graph(graph_id, status="success")

    def get_by_keys(
        self, graph_id: str, flight_keys: Sequence[str]
    ) -> dict[str, FlightMatchResultRecord]:
        """Resolve stored match results for deterministic flight_keys on ``graph_id``."""
        unique_keys = list(dict.fromkeys(flight_keys))
        if not unique_keys:
            return {}
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT {_FLIGHT_KEY_SQL} AS flight_key, {_SELECT_COLUMNS}
                FROM {FLIGHT_MATCH_RESULTS_TABLE}
                WHERE graph_id = :graph_id
                  AND {_FLIGHT_KEY_SQL} = ANY(:flight_keys)
                """,
                {"graph_id": graph_id, "flight_keys": unique_keys},
            ).fetchall()
        return {str(row[0]): _row_to_record(tuple(row[1:])) for row in rows}

    def existing_flight_ids(self, graph_id: str, movement: str) -> set[str]:
        """Return flight_ids that already have a persisted result for ``(graph_id, movement)``."""
        with self._database.connection() as connection:
            rows = connection.execute(
                f"SELECT flight_id FROM {FLIGHT_MATCH_RESULTS_TABLE} "
                "WHERE graph_id = :graph_id AND movement = :movement",
                {"graph_id": graph_id, "movement": movement},
            ).fetchall()
        return {str(row[0]) for row in rows}

    def query_flight_keys(
        self,
        graph_id: str,
        *,
        status: str | None = None,
        failure_type: str | None = None,
    ) -> list[str]:
        clauses = ["graph_id = :graph_id"]
        params: dict[str, Any] = {"graph_id": graph_id}
        if status is not None:
            clauses.append("status = :status")
            params["status"] = status
        if failure_type is not None:
            clauses.append("failure_type = :failure_type")
            params["failure_type"] = failure_type
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT {_FLIGHT_KEY_SQL} AS flight_key
                FROM {FLIGHT_MATCH_RESULTS_TABLE}
                WHERE {' AND '.join(clauses)}
                ORDER BY movement, flight_id
                """,
                params,
            ).fetchall()
        return [str(row[0]) for row in rows]

    def summarize(self, graph_id: str) -> dict[str, Any]:
        """Return aggregated match status and failure counts for ``graph_id``."""
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT status, failure_type, COUNT(*)::INTEGER
                FROM {FLIGHT_MATCH_RESULTS_TABLE}
                WHERE graph_id = :graph_id
                GROUP BY status, failure_type
                """,
                {"graph_id": graph_id},
            ).fetchall()
        matched = 0
        failed = 0
        failures: dict[str, int] = {}
        for status, failure_type, count in rows:
            n = int(count)
            if status == "success":
                matched += n
            else:
                failed += n
                key = str(failure_type or "failed")
                failures[key] = failures.get(key, 0) + n
        total = matched + failed
        return {
            "total_flights": total,
            "matched_flights": matched,
            "failed_flights": failed,
            "success_rate": matched / total if total else None,
            "failure_counts": failures,
        }

    def delete_one(self, graph_id: str, movement: str, flight_id: str) -> int:
        with self._database.connection(write=True) as connection:
            rows = connection.execute(
                f"DELETE FROM {FLIGHT_MATCH_RESULTS_TABLE} "
                "WHERE graph_id = :graph_id AND movement = :movement AND flight_id = :flight_id "
                "RETURNING flight_id",
                {"graph_id": graph_id, "movement": movement, "flight_id": flight_id},
            ).fetchall()
        return len(rows)

    def delete_for_graph(self, graph_id: str) -> int:
        with self._database.connection(write=True) as connection:
            rows = connection.execute(
                f"DELETE FROM {FLIGHT_MATCH_RESULTS_TABLE} "
                "WHERE graph_id = :graph_id RETURNING flight_id",
                {"graph_id": graph_id},
            ).fetchall()
        return len(rows)
