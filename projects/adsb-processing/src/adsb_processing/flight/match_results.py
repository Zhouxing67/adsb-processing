"""PostgreSQL persistence for flight matching results (public.flight_match_results)."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Double,
    Integer,
    Select,
    Text,
    and_,
    any_,
    cast,
    delete,
    func,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from adsb_processing.db import ConnectionProvider

from .keys import database_flight_key, split_flight_keys
from .surface_builds import mark_surface_stale
from .tables import FlightMatchResultRow, route_library_status_table

BATCH_UPSERT_SIZE = 1000
_DELETE_BATCH_SIZE = 500
_RL = route_library_status_table.c


@dataclass(frozen=True, slots=True)
class FlightMatchResultRecord:
    """One persisted match outcome for (graph_id, movement, flight_id)."""

    graph_id: str
    movement: str
    flight_id: str
    status: str
    phase1_succeeded: bool | None = None
    phase2_succeeded: bool | None = None
    failure_type: str | None = None
    error_kind: str | None = None
    reason: str | None = None
    stand_ref: str | None = None
    runway_ref: str | None = None
    route_id: str | None = None
    edges_json: str | None = None
    edge_count: int | None = None
    total_length_m: float | None = None
    observation_count: int | None = None
    elapsed_seconds: float = 0.0
    config: Mapping[str, Any] = field(default_factory=dict)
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


def _row_to_record(
    row: FlightMatchResultRow,
    *,
    edges_json: str | None = None,
    edge_count: int | None = None,
    total_length_m: float | None = None,
) -> FlightMatchResultRecord:
    return FlightMatchResultRecord(
        graph_id=row.graph_id,
        movement=row.movement,
        flight_id=row.flight_id,
        status=row.status,
        phase1_succeeded=row.phase1_succeeded,
        phase2_succeeded=row.phase2_succeeded,
        failure_type=row.failure_type,
        error_kind=row.error_kind,
        reason=row.reason,
        stand_ref=row.stand_ref,
        runway_ref=row.runway_ref,
        route_id=row.route_id,
        edges_json=edges_json,
        edge_count=edge_count,
        total_length_m=total_length_m,
        observation_count=row.observation_count,
        elapsed_seconds=float(row.elapsed_seconds or 0.0),
        config=dict(row.config_json) if isinstance(row.config_json, Mapping) else {},
        coverage_ratio=row.coverage_ratio,
        max_gap_m=row.max_gap_m,
        updated_at=row.updated_at,
        diagnostics=row.diagnostics,
    )


def _results_for_keys(
    graph_id: str, flight_keys: Sequence[str]
) -> Select[tuple[FlightMatchResultRow]] | None:
    movements, flight_ids = split_flight_keys(flight_keys)
    if not movements:
        return None
    keys = (
        func.unnest(cast(movements, ARRAY(Text)), cast(flight_ids, ARRAY(Text)))
        .table_valued("movement", "flight_id")
        .render_derived()
    )
    result = FlightMatchResultRow
    return (
        select(result)
        .join(keys, and_(result.movement == keys.c.movement, result.flight_id == keys.c.flight_id))
        .where(result.graph_id == graph_id)
    )


def release_route_references(session: Session, route_ids: Sequence[str | None]) -> int:
    """Decrement support_count for released route_ids and delete any that reach zero."""
    decrements = Counter(rid for rid in route_ids if rid is not None)
    if not decrements:
        return 0
    ordered_ids = sorted(decrements)
    deltas = [decrements[rid] for rid in ordered_ids]
    unnest = (
        func.unnest(cast(ordered_ids, ARRAY(Text)), cast(deltas, ARRAY(Integer)))
        .table_valued("route_id", "delta")
        .render_derived()
    )
    session.execute(
        update(route_library_status_table)
        .values(support_count=_RL.support_count - unnest.c.delta)
        .where(_RL.route_id == unnest.c.route_id)
    )
    deleted_ids = session.scalars(
        delete(route_library_status_table)
        .where(
            _RL.route_id == any_(cast(ordered_ids, ARRAY(Text))),
            _RL.support_count <= 0,
        )
        .returning(_RL.route_id)
    ).all()
    return len(deleted_ids)


def lock_existing_route_ids(
    session: Session,
    keys: Sequence[tuple[str, str, str]],
) -> dict[tuple[str, str, str], str | None]:
    """Lock existing match result rows for ``(graph_id, movement, flight_id)`` keys."""
    if not keys:
        return {}
    ordered = sorted(set(keys))
    unnest = (
        func.unnest(
            cast([k[0] for k in ordered], ARRAY(Text)),
            cast([k[1] for k in ordered], ARRAY(Text)),
            cast([k[2] for k in ordered], ARRAY(Text)),
        )
        .table_valued("graph_id", "movement", "flight_id")
        .render_derived()
    )
    mr = FlightMatchResultRow
    stmt = (
        select(mr.graph_id, mr.movement, mr.flight_id, mr.route_id)
        .join(
            unnest,
            and_(
                mr.graph_id == unnest.c.graph_id,
                mr.movement == unnest.c.movement,
                mr.flight_id == unnest.c.flight_id,
            ),
        )
        .order_by(mr.graph_id, mr.movement, mr.flight_id)
        .with_for_update()
    )
    return {
        (str(gid), str(mov), str(fid)): (str(rid) if rid is not None else None)
        for gid, mov, fid, rid in session.execute(stmt)
    }


def upsert_match_records_in_session(
    session: Session,
    records: Sequence[FlightMatchResultRecord],
    *,
    now: datetime | None = None,
) -> int:
    """Upsert match result rows inside an existing write transaction."""
    if not records:
        return 0
    timestamp = now or datetime.now(timezone.utc)
    upsert_columns = [
        "graph_id",
        "movement",
        "flight_id",
        "status",
        "phase1_succeeded",
        "phase2_succeeded",
        "failure_type",
        "error_kind",
        "reason",
        "stand_ref",
        "runway_ref",
        "observation_count",
        "elapsed_seconds",
        "config_json",
        "coverage_ratio",
        "max_gap_m",
        "diagnostics",
        "route_id",
        "updated_at",
    ]
    for offset in range(0, len(records), BATCH_UPSERT_SIZE):
        chunk = records[offset : offset + BATCH_UPSERT_SIZE]
        # Fixed UNNEST shape keeps SQL compilation O(1) regardless of batch size.
        unnest = (
            func.unnest(
                cast([item.graph_id for item in chunk], ARRAY(Text)),
                cast([item.movement for item in chunk], ARRAY(Text)),
                cast([item.flight_id for item in chunk], ARRAY(Text)),
                cast([item.status for item in chunk], ARRAY(Text)),
                cast([item.phase1_succeeded for item in chunk], ARRAY(Boolean)),
                cast([item.phase2_succeeded for item in chunk], ARRAY(Boolean)),
                cast([item.failure_type for item in chunk], ARRAY(Text)),
                cast([item.error_kind for item in chunk], ARRAY(Text)),
                cast([item.reason for item in chunk], ARRAY(Text)),
                cast([item.stand_ref for item in chunk], ARRAY(Text)),
                cast([item.runway_ref for item in chunk], ARRAY(Text)),
                cast([item.observation_count for item in chunk], ARRAY(Integer)),
                cast([float(item.elapsed_seconds) for item in chunk], ARRAY(Double)),
                cast(
                    [
                        json.dumps(
                            dict(item.config), ensure_ascii=False, separators=(",", ":")
                        )
                        for item in chunk
                    ],
                    ARRAY(Text),
                ),
                cast([item.coverage_ratio for item in chunk], ARRAY(Double)),
                cast([item.max_gap_m for item in chunk], ARRAY(Double)),
                cast(
                    [json.dumps(item.diagnostics) if item.diagnostics else None for item in chunk],
                    ARRAY(Text),
                ),
                cast([item.route_id for item in chunk], ARRAY(Text)),
                cast([item.updated_at or timestamp for item in chunk], ARRAY(DateTime(True))),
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
            u.phase1_succeeded,
            u.phase2_succeeded,
            u.failure_type,
            u.error_kind,
            u.reason,
            u.stand_ref,
            u.runway_ref,
            u.observation_count,
            u.elapsed_seconds,
            cast(u.config_json, JSONB),
            u.coverage_ratio,
            u.max_gap_m,
            cast(u.diagnostics, JSONB),
            u.route_id,
            u.updated_at,
        )
        insert_stmt = pg_insert(FlightMatchResultRow).from_select(upsert_columns, source_select)
        excluded = insert_stmt.excluded
        upsert_stmt = insert_stmt.on_conflict_do_update(
            index_elements=["graph_id", "movement", "flight_id"],
            set_={
                "status": excluded.status,
                "phase1_succeeded": excluded.phase1_succeeded,
                "phase2_succeeded": excluded.phase2_succeeded,
                "failure_type": excluded.failure_type,
                "error_kind": excluded.error_kind,
                "reason": excluded.reason,
                "stand_ref": excluded.stand_ref,
                "runway_ref": excluded.runway_ref,
                "observation_count": excluded.observation_count,
                "elapsed_seconds": excluded.elapsed_seconds,
                "config_json": excluded.config_json,
                "coverage_ratio": excluded.coverage_ratio,
                "max_gap_m": excluded.max_gap_m,
                "diagnostics": excluded.diagnostics,
                "route_id": excluded.route_id,
                "updated_at": excluded.updated_at,
            },
        )
        session.execute(upsert_stmt)
    return len(records)


class FlightMatchResultRepository:
    """Shared PostgreSQL store for batch and workbench flight match outcomes."""

    def __init__(self, database: ConnectionProvider) -> None:
        self._database = database

    @property
    def database(self) -> ConnectionProvider:
        return self._database

    def upsert_many(
        self,
        records: Sequence[FlightMatchResultRecord],
        *,
        acquire_routes: Callable[[Session, Mapping[str, int]], None] | None = None,
    ) -> int:
        """Replace bindings atomically. The pipeline can acquire new routes in this session."""
        if not records:
            return 0
        deduped = list(
            {(item.graph_id, item.movement, item.flight_id): item for item in records}.values()
        )
        with self._database.session(write=True) as session:
            existing = lock_existing_route_ids(
                session, [(item.graph_id, item.movement, item.flight_id) for item in deduped]
            )
            increments: Counter[str] = Counter()
            released: list[str] = []
            for item in deduped:
                old_rid = existing.get((item.graph_id, item.movement, item.flight_id))
                if old_rid == item.route_id:
                    continue
                if item.route_id is not None:
                    increments[item.route_id] += 1
                if old_rid is not None:
                    released.append(old_rid)
            if increments and acquire_routes is not None:
                acquire_routes(session, increments)
            elif increments:
                ordered_inc = sorted(increments)
                inc_unnest = (
                    func.unnest(
                        cast(ordered_inc, ARRAY(Text)),
                        cast([increments[rid] for rid in ordered_inc], ARRAY(Integer)),
                    )
                    .table_valued("route_id", "delta")
                    .render_derived()
                )
                session.execute(
                    update(route_library_status_table)
                    .values(support_count=_RL.support_count + inc_unnest.c.delta)
                    .where(_RL.route_id == inc_unnest.c.route_id)
                )
            upsert_match_records_in_session(session, deduped)
            release_route_references(session, released)
            for graph_id in sorted({item.graph_id for item in deduped}):
                mark_surface_stale(session, graph_id=graph_id, reason="matches_updated")
        return len(deduped)

    def list_for_graph(
        self,
        graph_id: str,
        *,
        status: str | None = None,
    ) -> list[FlightMatchResultRecord]:
        stmt = (
            select(
                FlightMatchResultRow,
                _RL.edges_json,
                _RL.edge_count,
                _RL.total_length_m,
            )
            .outerjoin(route_library_status_table, _RL.route_id == FlightMatchResultRow.route_id)
            .where(FlightMatchResultRow.graph_id == graph_id)
            .order_by(FlightMatchResultRow.movement, FlightMatchResultRow.flight_id)
        )
        if status is not None:
            stmt = stmt.where(FlightMatchResultRow.status == status)
        with self._database.session() as session:
            rows = session.execute(stmt).all()
        return [
            _row_to_record(row, edges_json=edges, edge_count=edge_count, total_length_m=length)
            for row, edges, edge_count, length in rows
        ]

    def get_by_keys(
        self, graph_id: str, flight_keys: Sequence[str]
    ) -> dict[str, FlightMatchResultRecord]:
        """Resolve stored match results for flight_keys on ``graph_id`` via primary key."""
        query = _results_for_keys(graph_id, flight_keys)
        if query is None:
            return {}
        stmt = query.add_columns(_RL.edges_json, _RL.edge_count, _RL.total_length_m).outerjoin(
            route_library_status_table, _RL.route_id == FlightMatchResultRow.route_id
        )
        with self._database.session() as session:
            rows = session.execute(stmt).all()
        return {
            database_flight_key(row.movement, row.flight_id): _row_to_record(
                row, edges_json=edges, edge_count=edge_count, total_length_m=length
            )
            for row, edges, edge_count, length in rows
        }

    def reasons_by_keys(
        self, graph_id: str, flight_keys: Sequence[str]
    ) -> dict[str, str | None]:
        query = _results_for_keys(graph_id, flight_keys)
        if query is None:
            return {}
        mr = FlightMatchResultRow
        stmt = query.with_only_columns(mr.movement, mr.flight_id, mr.reason)
        with self._database.session() as session:
            return {
                database_flight_key(movement, fid): reason
                for movement, fid, reason in session.execute(stmt)
            }

    def current_success_keys(
        self,
        graph_id: str,
        flight_keys: Sequence[str],
        config: Mapping[str, Any],
    ) -> set[str]:
        """Only reuse successful matches under the same graph and configuration."""
        query = _results_for_keys(graph_id, flight_keys)
        if query is None:
            return set()
        result = FlightMatchResultRow
        keys = query.with_only_columns(result.movement, result.flight_id).where(
            result.status == "success", result.config_json == dict(config)
        )
        with self._database.session() as session:
            return {database_flight_key(m, fid) for m, fid in session.execute(keys)}

    def existing_flight_ids(
        self, graph_id: str, movement: str, config: Mapping[str, Any] | None = None
    ) -> set[str]:
        """Return persisted IDs, optionally requiring exact matching configuration."""
        row = FlightMatchResultRow
        query = select(row.flight_id).where(
            row.graph_id == graph_id, row.movement == movement, row.is_standard()
        )
        if config is not None:
            query = query.where(row.config_json == dict(config))
        with self._database.session() as session:
            return set(session.scalars(query))

    def delete_many(
        self, graph_id: str | None, pairs: Sequence[tuple[str, str]]
    ) -> int:
        """Release bindings on one graph, or all graphs for edited observations."""
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return 0
        row = FlightMatchResultRow
        released: list[str | None] = []
        graphs: set[str] = set()
        with self._database.session(write=True) as session:
            for offset in range(0, len(deduped), _DELETE_BATCH_SIZE):
                chunk = deduped[offset : offset + _DELETE_BATCH_SIZE]
                stmt = delete(row).where(tuple_(row.movement, row.flight_id).in_(chunk))
                if graph_id is not None:
                    stmt = stmt.where(row.graph_id == graph_id)
                for gid, rid in session.execute(stmt.returning(row.graph_id, row.route_id)):
                    graphs.add(gid)
                    released.append(rid)
            release_route_references(session, released)
            for gid in sorted(graphs):
                mark_surface_stale(session, graph_id=gid, reason="matches_deleted")
        return len(released)
