"""PostgreSQL persistence for flight matching results (public.flight_match_results)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, Double, Integer, Text, and_, cast, delete, func, select, tuple_
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert

from db import ConnectionProvider

from .keys import split_flight_keys
from .tables import FlightMatchResultRow

BATCH_UPSERT_SIZE = 500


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
    diagnostics: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class FlightMatchSummary:
    graph_id: str | None = None
    status: str = "unmatched"
    config: Mapping[str, Any] = field(default_factory=dict)
    reason: str | None = None
    error_kind: str | None = None
    failure_type: str | None = None
    diagnostics: dict[str, Any] | None = None
    elapsed_seconds: float = 0.0
    updated_at: datetime | None = None
    has_edges: bool = False

    @classmethod
    def from_record(cls, record: FlightMatchResultRecord, *, has_edges: bool) -> FlightMatchSummary:
        return cls(
            graph_id=record.graph_id, status=record.status, config=record.config,
            reason=record.reason, error_kind=record.error_kind, failure_type=record.failure_type,
            diagnostics=record.diagnostics, elapsed_seconds=record.elapsed_seconds,
            updated_at=record.updated_at, has_edges=has_edges,
        )


def _row_to_record(row: FlightMatchResultRow) -> FlightMatchResultRecord:
    return FlightMatchResultRecord(
        graph_id=row.graph_id,
        movement=row.movement,
        flight_id=row.flight_id,
        status=row.status,
        failure_type=row.failure_type,
        error_kind=row.error_kind,
        reason=row.reason,
        stand_ref=row.stand_ref,
        runway_ref=row.runway_ref,
        edges_json=row.edges_json,
        edge_count=row.edge_count,
        total_length_m=row.total_length_m,
        observation_count=row.observation_count,
        elapsed_seconds=float(row.elapsed_seconds or 0.0),
        source=row.source,
        config=dict(row.config_json) if isinstance(row.config_json, Mapping) else {},
        match_source=row.match_source,
        coverage_ratio=row.coverage_ratio,
        max_gap_m=row.max_gap_m,
        updated_at=row.updated_at,
        diagnostics=row.diagnostics,
    )


class FlightMatchResultRepository:
    """Shared PostgreSQL store for batch and workbench flight match outcomes."""

    def __init__(self, database: ConnectionProvider) -> None:
        self._database = database

    def upsert_many(self, records: Sequence[FlightMatchResultRecord]) -> int:
        """Atomically upsert match results by (graph_id, movement, flight_id)."""
        if not records:
            return 0
        deduped = list(
            {(item.graph_id, item.movement, item.flight_id): item for item in records}.values()
        )
        now = datetime.now(timezone.utc)
        upsert_columns = [
            "graph_id",
            "movement",
            "flight_id",
            "status",
            "failure_type",
            "error_kind",
            "reason",
            "stand_ref",
            "runway_ref",
            "edges_json",
            "edge_count",
            "total_length_m",
            "observation_count",
            "elapsed_seconds",
            "source",
            "config_json",
            "match_source",
            "coverage_ratio",
            "max_gap_m",
            "diagnostics",
            "updated_at",
        ]
        with self._database.session(write=True) as session:
            for offset in range(0, len(deduped), BATCH_UPSERT_SIZE):
                chunk = deduped[offset : offset + BATCH_UPSERT_SIZE]
                # Fixed UNNEST shape keeps SQL compilation O(1) regardless of batch size.
                unnest = (
                    func.unnest(
                        cast([item.graph_id for item in chunk], ARRAY(Text)),
                        cast([item.movement for item in chunk], ARRAY(Text)),
                        cast([item.flight_id for item in chunk], ARRAY(Text)),
                        cast([item.status for item in chunk], ARRAY(Text)),
                        cast([item.failure_type for item in chunk], ARRAY(Text)),
                        cast([item.error_kind for item in chunk], ARRAY(Text)),
                        cast([item.reason for item in chunk], ARRAY(Text)),
                        cast([item.stand_ref for item in chunk], ARRAY(Text)),
                        cast([item.runway_ref for item in chunk], ARRAY(Text)),
                        cast([item.edges_json for item in chunk], ARRAY(Text)),
                        cast([item.edge_count for item in chunk], ARRAY(Integer)),
                        cast([item.total_length_m for item in chunk], ARRAY(Double)),
                        cast([item.observation_count for item in chunk], ARRAY(Integer)),
                        cast([float(item.elapsed_seconds) for item in chunk], ARRAY(Double)),
                        cast([item.source for item in chunk], ARRAY(Text)),
                        cast(
                            [
                                json.dumps(
                                    dict(item.config), ensure_ascii=False, separators=(",", ":")
                                )
                                for item in chunk
                            ],
                            ARRAY(Text),
                        ),
                        cast([item.match_source for item in chunk], ARRAY(Text)),
                        cast([item.coverage_ratio for item in chunk], ARRAY(Double)),
                        cast([item.max_gap_m for item in chunk], ARRAY(Double)),
                        cast(
                            [json.dumps(item.diagnostics) if item.diagnostics else None
                             for item in chunk],
                            ARRAY(Text),
                        ),
                        cast([item.updated_at or now for item in chunk], ARRAY(DateTime(True))),
                    )
                    .table_valued(*upsert_columns)
                    .render_derived()
                )
                u = unnest.c
                source_select = select(
                    u.graph_id,
                    u.movement,
                    u.flight_id,
                    u.status,
                    u.failure_type,
                    u.error_kind,
                    u.reason,
                    u.stand_ref,
                    u.runway_ref,
                    u.edges_json,
                    u.edge_count,
                    u.total_length_m,
                    u.observation_count,
                    u.elapsed_seconds,
                    u.source,
                    cast(u.config_json, JSONB),
                    u.match_source,
                    u.coverage_ratio,
                    u.max_gap_m,
                    cast(u.diagnostics, JSONB),
                    u.updated_at,
                )
                insert_stmt = pg_insert(FlightMatchResultRow).from_select(
                    upsert_columns, source_select
                )
                excluded = insert_stmt.excluded
                upsert_stmt = insert_stmt.on_conflict_do_update(
                    index_elements=["graph_id", "movement", "flight_id"],
                    set_={
                        "status": excluded.status,
                        "failure_type": excluded.failure_type,
                        "error_kind": excluded.error_kind,
                        "reason": excluded.reason,
                        "stand_ref": excluded.stand_ref,
                        "runway_ref": excluded.runway_ref,
                        "edges_json": excluded.edges_json,
                        "edge_count": excluded.edge_count,
                        "total_length_m": excluded.total_length_m,
                        "observation_count": excluded.observation_count,
                        "elapsed_seconds": excluded.elapsed_seconds,
                        "source": excluded.source,
                        "config_json": excluded.config_json,
                        "match_source": excluded.match_source,
                        "coverage_ratio": excluded.coverage_ratio,
                        "max_gap_m": excluded.max_gap_m,
                        "diagnostics": excluded.diagnostics,
                        "route_id": None,
                        "updated_at": excluded.updated_at,
                    },
                )
                session.execute(upsert_stmt)
        return len(deduped)

    def list_for_graph(
        self,
        graph_id: str,
        *,
        status: str | None = None,
    ) -> list[FlightMatchResultRecord]:
        stmt = (
            select(FlightMatchResultRow)
            .where(FlightMatchResultRow.graph_id == graph_id)
            .order_by(FlightMatchResultRow.movement, FlightMatchResultRow.flight_id)
        )
        if status is not None:
            stmt = stmt.where(FlightMatchResultRow.status == status)
        with self._database.session() as session:
            rows = session.scalars(stmt).all()
        return [_row_to_record(row) for row in rows]

    def get_by_keys(
        self, graph_id: str, flight_keys: Sequence[str]
    ) -> dict[str, FlightMatchResultRecord]:
        """Resolve stored match results for flight_keys on ``graph_id`` via primary key."""
        movements, flight_ids = split_flight_keys(flight_keys)
        if not movements:
            return {}
        unnest = (
            func.unnest(
                cast(movements, ARRAY(Text)),
                cast(flight_ids, ARRAY(Text)),
            )
            .table_valued("_m", "_fid")
            .render_derived()
        )
        with self._database.session() as session:
            rows = session.scalars(
                select(FlightMatchResultRow)
                .join(
                    unnest,
                    and_(
                        FlightMatchResultRow.movement == unnest.c._m,
                        FlightMatchResultRow.flight_id == unnest.c._fid,
                    ),
                )
                .where(FlightMatchResultRow.graph_id == graph_id)
            ).all()
        return {f"{row.movement}:{row.flight_id}": _row_to_record(row) for row in rows}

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
        unnest = (
            func.unnest(
                cast(movements, ARRAY(Text)),
                cast(flight_ids, ARRAY(Text)),
            )
            .table_valued("_m", "_fid")
            .render_derived()
        )
        with self._database.session() as session:
            rows = session.execute(
                select(FlightMatchResultRow.movement, FlightMatchResultRow.flight_id)
                .join(
                    unnest,
                    and_(
                        FlightMatchResultRow.movement == unnest.c._m,
                        FlightMatchResultRow.flight_id == unnest.c._fid,
                    ),
                )
                .where(
                    FlightMatchResultRow.graph_id == graph_id,
                    FlightMatchResultRow.status == "success",
                    FlightMatchResultRow.config_json == dict(config),
                )
            ).all()
        return {f"{movement}:{flight_id}" for movement, flight_id in rows}

    def existing_flight_ids(self, graph_id: str, movement: str) -> set[str]:
        """Return flight_ids that already have a persisted result for ``(graph_id, movement)``."""
        with self._database.session() as session:
            rows = session.scalars(
                select(FlightMatchResultRow.flight_id).where(
                    FlightMatchResultRow.graph_id == graph_id,
                    FlightMatchResultRow.movement == movement,
                )
            ).all()
        return set(rows)

    def delete_one(self, graph_id: str, movement: str, flight_id: str) -> int:
        with self._database.session(write=True) as session:
            rows = session.scalars(
                delete(FlightMatchResultRow)
                .where(
                    FlightMatchResultRow.graph_id == graph_id,
                    FlightMatchResultRow.movement == movement,
                    FlightMatchResultRow.flight_id == flight_id,
                )
                .returning(FlightMatchResultRow.flight_id)
            ).all()
        return len(rows)

    def delete_many(self, graph_id: str, pairs: Sequence[tuple[str, str]]) -> int:
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return 0
        deleted = 0
        with self._database.session(write=True) as session:
            for offset in range(0, len(deduped), BATCH_UPSERT_SIZE):
                chunk = deduped[offset : offset + BATCH_UPSERT_SIZE]
                stmt = (
                    delete(FlightMatchResultRow)
                    .where(
                        FlightMatchResultRow.graph_id == graph_id,
                        tuple_(
                            FlightMatchResultRow.movement, FlightMatchResultRow.flight_id
                        ).in_(chunk),
                    )
                    .returning(FlightMatchResultRow.flight_id)
                )
                deleted += len(session.scalars(stmt).all())
        return deleted
