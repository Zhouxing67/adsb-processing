"""PostgreSQL persistence for flight matching results (public.flight_match_results)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from db import ConnectionProvider

from .keys import split_flight_keys

FLIGHT_MATCH_RESULTS_TABLE = "public.flight_match_results"
BATCH_UPSERT_SIZE = 500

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

    def __init__(self, database: ConnectionProvider) -> None:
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
                        route_id = NULL,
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

    def get_by_keys(
        self, graph_id: str, flight_keys: Sequence[str]
    ) -> dict[str, FlightMatchResultRecord]:
        """Resolve stored match results for flight_keys on ``graph_id`` via primary key."""
        movements, flight_ids = split_flight_keys(flight_keys)
        if not movements:
            return {}
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                FROM {FLIGHT_MATCH_RESULTS_TABLE} AS m
                JOIN UNNEST(
                    CAST(:movements AS TEXT[]),
                    CAST(:flight_ids AS TEXT[])
                ) AS target(_m, _fid)
                  ON m.movement = target._m AND m.flight_id = target._fid
                WHERE m.graph_id = :graph_id
                """,
                {"graph_id": graph_id, "movements": movements, "flight_ids": flight_ids},
            ).fetchall()
        output: dict[str, FlightMatchResultRecord] = {}
        for row in rows:
            record = _row_to_record(tuple(row))
            output[f"{record.movement}:{record.flight_id}"] = record
        return output

    def current_success_keys(
        self,
        graph_id: str,
        flight_keys: Sequence[str],
        config: Mapping[str, Any],
    ) -> set[str]:
        """Return flight_keys already persisted as status='success' with matching config_json."""
        movements, flight_ids = split_flight_keys(flight_keys)
        if not movements:
            return set()
        config_json = json.dumps(dict(config), ensure_ascii=False, separators=(",", ":"))
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT m.movement, m.flight_id
                FROM {FLIGHT_MATCH_RESULTS_TABLE} AS m
                JOIN UNNEST(
                    CAST(:movements AS TEXT[]),
                    CAST(:flight_ids AS TEXT[])
                ) AS target(_m, _fid)
                  ON m.movement = target._m AND m.flight_id = target._fid
                WHERE m.graph_id = :graph_id
                  AND m.status = 'success'
                  AND m.config_json = CAST(:config_json AS JSONB)
                """,
                {
                    "graph_id": graph_id,
                    "config_json": config_json,
                    "movements": movements,
                    "flight_ids": flight_ids,
                },
            ).fetchall()
        return {f"{row[0]}:{row[1]}" for row in rows}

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
                SELECT movement, flight_id
                FROM {FLIGHT_MATCH_RESULTS_TABLE}
                WHERE {' AND '.join(clauses)}
                ORDER BY movement, flight_id
                """,
                params,
            ).fetchall()
        return [f"{row[0]}:{row[1]}" for row in rows]

    def delete_one(self, graph_id: str, movement: str, flight_id: str) -> int:
        with self._database.connection(write=True) as connection:
            rows = connection.execute(
                f"DELETE FROM {FLIGHT_MATCH_RESULTS_TABLE} "
                "WHERE graph_id = :graph_id AND movement = :movement AND flight_id = :flight_id "
                "RETURNING flight_id",
                {"graph_id": graph_id, "movement": movement, "flight_id": flight_id},
            ).fetchall()
        return len(rows)

    def delete_many(self, graph_id: str, pairs: Sequence[tuple[str, str]]) -> int:
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return 0
        movements = [movement for movement, _ in deduped]
        flight_ids = [flight_id for _, flight_id in deduped]
        with self._database.connection(write=True) as connection:
            rows = connection.execute(
                f"DELETE FROM {FLIGHT_MATCH_RESULTS_TABLE} AS m "
                "USING unnest("
                "CAST(:movements AS TEXT[]), "
                "CAST(:flight_ids AS TEXT[])"
                ") AS target(movement, flight_id) "
                "WHERE m.graph_id = :graph_id "
                "AND m.movement = target.movement "
                "AND m.flight_id = target.flight_id "
                "RETURNING m.flight_id",
                {
                    "graph_id": graph_id,
                    "movements": movements,
                    "flight_ids": flight_ids,
                },
            ).fetchall()
        return len(rows)
