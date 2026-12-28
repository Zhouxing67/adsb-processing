"""PostgreSQL persistence and OD-indexed queries for public.route_library (SQLAlchemy 2.0)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Integer,
    Text,
    any_,
    cast,
    delete,
    func,
    literal,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session, aliased

from db import ConnectionProvider
from db.snapshot import SnapshotCache, snapshot_marker

from .anomalies import RouteAnomalyReport
from .models import (
    AnomalyStatus,
    RouteEntry,
    RouteFlightMatch,
    RouteSource,
    RouteStatus,
    deserialize_edges,
    normalize_movement,
    normalize_runway_ref,
    normalize_stand_ref,
)
from .reference import mark_graph_stale
from .tables import RouteLibraryRow, match_result_route_ref_table

BATCH_INSERT_SIZE = 1000
_MR = match_result_route_ref_table.c

_SUMMARY_COLUMNS = (
    RouteLibraryRow.route_id,
    RouteLibraryRow.graph_id,
    RouteLibraryRow.movement,
    RouteLibraryRow.stand_ref,
    RouteLibraryRow.runway_ref,
    RouteLibraryRow.runway_interface_node,
    RouteLibraryRow.edge_count,
    RouteLibraryRow.total_length_m,
    RouteLibraryRow.status,
    RouteLibraryRow.anomaly_status,
    RouteLibraryRow.anomaly_reasons,
    RouteLibraryRow.source,
    RouteLibraryRow.note,
    RouteLibraryRow.created_at,
    RouteLibraryRow.updated_at,
)


def _route_order_by(
    sort_by: str | None,
    sort_dir: str | None,
    *,
    flight_count_expr: ColumnElement[Any] | None = None,
    row: type[RouteLibraryRow] = RouteLibraryRow,
) -> tuple[Any, ...]:
    default_order = (row.movement, row.stand_ref, row.runway_ref, row.total_length_m, row.route_id)
    if sort_by is None:
        return default_order
    if sort_by == "flight_count":
        column: Any = flight_count_expr
    else:
        column = {"total_length_m": row.total_length_m, "edge_count": row.edge_count}.get(sort_by)
    if column is None:
        raise ValueError(f"Unsupported route sort_by: {sort_by!r}")
    direction = (sort_dir or "desc").lower()
    if direction not in {"asc", "desc"}:
        raise ValueError(f"Unsupported sort_dir: {sort_dir!r}")
    primary = column.desc() if direction == "desc" else column.asc()
    return (primary, *default_order)


def _flight_count_subquery(
    clauses: Sequence[ColumnElement[bool]], *, graph_id: str | None = None
) -> Any:
    stmt = (
        select(
            _MR.route_id.label("route_id"),
            cast(func.count(), Integer).label("flight_count"),
        )
        .where(_MR.route_id.is_not(None))
        .group_by(_MR.route_id)
    )
    if graph_id is not None:
        stmt = stmt.where(_MR.graph_id == graph_id)
    # Unfiltered pages already cover the graph. For narrower searches, let
    # PostgreSQL choose between indexed lookups and a hash join on candidate IDs.
    if clauses and (graph_id is None or len(clauses) > 1):
        candidates = select(RouteLibraryRow.route_id).where(*clauses)
        stmt = stmt.where(_MR.route_id.in_(candidates))
    return stmt.subquery()


def _flight_counts_for_routes(session: Session, route_ids: Sequence[str]) -> dict[str, int]:
    if not route_ids:
        return {}
    rows = session.execute(
        select(_MR.route_id, func.count())
        .where(_MR.route_id == any_(cast(list(route_ids), ARRAY(Text))))
        .group_by(_MR.route_id)
    ).all()
    return {str(rid): int(cnt) for rid, cnt in rows if rid is not None}


def _row_to_entry(row: RouteLibraryRow, flight_count: int) -> RouteEntry:
    return RouteEntry(
        route_id=row.route_id,
        graph_id=row.graph_id,
        movement=row.movement,
        stand_ref=row.stand_ref,
        runway_ref=row.runway_ref,
        runway_interface_node=row.runway_interface_node,
        edges=deserialize_edges(row.edges_json),
        edge_count=row.edge_count,
        total_length_m=row.total_length_m,
        flight_count=flight_count,
        status=RouteStatus(row.status),
        anomaly_status=AnomalyStatus(row.anomaly_status),
        anomaly_reasons=tuple(row.anomaly_reasons),
        source=RouteSource(row.source),
        note=row.note,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _summary_mapping_to_dict(row: RowMapping) -> dict[str, Any]:
    return {
        "route_id": str(row["route_id"]),
        "graph_id": str(row["graph_id"]),
        "movement": str(row["movement"]),
        "stand_ref": str(row["stand_ref"]),
        "runway_ref": str(row["runway_ref"]),
        "runway_interface_node": str(row["runway_interface_node"]),
        "edge_count": int(row["edge_count"]),
        "total_length_m": float(row["total_length_m"]),
        "flight_count": int(row["flight_count"]),
        "status": RouteStatus(str(row["status"])).value,
        "anomaly_status": row["anomaly_status"],
        "anomaly_reasons": row["anomaly_reasons"],
        "source": RouteSource(str(row["source"])).value,
        "note": str(row["note"]) if row["note"] is not None else None,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _build_route_clauses(
    *,
    graph_id: str | None = None,
    movement: str | None = None,
    stand_refs: Sequence[str] | None = None,
    runway_refs: Sequence[str] | None = None,
    runway_interface_nodes: Sequence[str] = (),
    status: RouteStatus | str | None = None,
    anomaly_status: str | None = None,
    query: str = "",
) -> list[ColumnElement[bool]] | None:
    """Build SQLAlchemy WHERE predicates. Returns None when a list filter is explicitly empty."""
    clauses: list[ColumnElement[bool]] = []
    if graph_id is not None:
        clauses.append(RouteLibraryRow.graph_id == graph_id)
    if movement is not None:
        clauses.append(RouteLibraryRow.movement == normalize_movement(movement))
    if stand_refs is not None:
        normalized_stands = list(dict.fromkeys(normalize_stand_ref(ref) for ref in stand_refs))
        if not normalized_stands:
            return None
        clauses.append(RouteLibraryRow.stand_ref == any_(cast(normalized_stands, ARRAY(Text))))
    if runway_refs is not None:
        normalized_runways = list(
            dict.fromkeys(normalize_runway_ref(raw) for raw in runway_refs if raw.strip())
        )
        if not normalized_runways:
            return None
        clauses.append(RouteLibraryRow.runway_ref == any_(cast(normalized_runways, ARRAY(Text))))
    if runway_interface_nodes:
        clauses.append(
            RouteLibraryRow.runway_interface_node
            == any_(cast(list(runway_interface_nodes), ARRAY(Text)))
        )
    if anomaly_status is not None:
        clauses.append(RouteLibraryRow.anomaly_status == AnomalyStatus(anomaly_status).value)
    if status is not None:
        clauses.append(RouteLibraryRow.status == RouteStatus(status).value)
    search = query.strip().casefold()
    if search:
        clauses.append(
            or_(
                func.strpos(func.lower(RouteLibraryRow.route_id), search) > 0,
                func.strpos(func.lower(RouteLibraryRow.stand_ref), search) > 0,
                func.strpos(func.lower(func.coalesce(RouteLibraryRow.runway_ref, "")), search) > 0,
                func.strpos(func.lower(RouteLibraryRow.runway_interface_node), search) > 0,
                func.strpos(func.lower(func.coalesce(RouteLibraryRow.note, "")), search) > 0,
            )
        )
    return clauses


class RouteLibraryRepository:
    """Own idempotent inserts, review updates, and OD-indexed lookups."""

    def __init__(self, database: ConnectionProvider) -> None:
        self._database = database
        self._metadata = SnapshotCache[dict[str, Any]]()

    def count_graph(self, graph_id: str) -> int:
        """Count all routes belonging to one graph, regardless of review status."""
        with self._database.session() as session:
            return int(session.scalar(
                select(func.count()).select_from(RouteLibraryRow)
                .where(RouteLibraryRow.graph_id == graph_id)
            ) or 0)

    def clear_graph(self, graph_id: str) -> int:
        """Delete a graph's routes; foreign keys detach matching flights atomically."""
        with self._database.session(write=True) as session:
            deleted = (
                delete(RouteLibraryRow)
                .where(RouteLibraryRow.graph_id == graph_id)
                .returning(RouteLibraryRow.route_id)
                .cte("deleted")
            )
            count = int(session.scalar(select(func.count()).select_from(deleted)) or 0)
            if count:
                mark_graph_stale(session, [graph_id], "routes_cleared")
            return count

    def _insert_entries(
        self,
        session: Session,
        entries: Sequence[RouteEntry],
    ) -> tuple[int, int]:
        if not entries:
            return 0, 0
        deduped = list({entry.route_id: entry for entry in entries}.values())
        now = datetime.now(timezone.utc)
        inserted = 0
        existing = 0
        for offset in range(0, len(deduped), BATCH_INSERT_SIZE):
            chunk = deduped[offset : offset + BATCH_INSERT_SIZE]
            payload = [
                {
                    "route_id": entry.route_id,
                    "graph_id": entry.graph_id,
                    "movement": entry.movement,
                    "stand_ref": entry.stand_ref,
                    "runway_ref": entry.runway_ref,
                    "runway_interface_node": entry.runway_interface_node,
                    "edges_json": entry.edges_json,
                    "edge_count": entry.edge_count,
                    "total_length_m": entry.total_length_m,
                    "status": entry.status.value,
                    "anomaly_status": entry.anomaly_status.value,
                    "anomaly_reasons": entry.anomaly_reasons,
                    "source": entry.source.value,
                    "note": entry.note,
                    "created_at": entry.created_at or now,
                    "updated_at": entry.updated_at or now,
                }
                for entry in chunk
            ]
            stmt = (
                pg_insert(RouteLibraryRow)
                .on_conflict_do_nothing(index_elements=["route_id"])
                .returning(RouteLibraryRow.route_id)
            )
            # Bind rows separately so SQLAlchemy can reuse the compiled insertmanyvalues plan.
            chunk_inserted = len(session.connection().execute(stmt, payload).all())
            inserted += chunk_inserted
            existing += len(chunk) - chunk_inserted
        return inserted, existing

    def _bind_flight_matches(
        self,
        session: Session,
        flight_matches: Sequence[RouteFlightMatch],
    ) -> None:
        if not flight_matches:
            return
        deduped = list(
            {(item.movement, item.flight_id): item for item in flight_matches}.values()
        )
        # A generic plan can estimate unnest at 10 rows and scan the entire
        # batch for each newly inserted route before statistics catch up.
        session.execute(text("SET LOCAL plan_cache_mode = force_custom_plan"))
        for offset in range(0, len(deduped), BATCH_INSERT_SIZE):
            chunk = deduped[offset : offset + BATCH_INSERT_SIZE]
            unnest = (
                func.unnest(
                    cast([item.route_id for item in chunk], ARRAY(Text)),
                    cast([item.movement for item in chunk], ARRAY(Text)),
                    cast([item.flight_id for item in chunk], ARRAY(Text)),
                )
                .table_valued("route_id", "movement", "flight_id")
                .render_derived()
            )
            session.execute(
                update(match_result_route_ref_table)
                .values(route_id=unnest.c.route_id)
                .where(
                    RouteLibraryRow.route_id == unnest.c.route_id,
                    _MR.graph_id == RouteLibraryRow.graph_id,
                    _MR.movement == unnest.c.movement,
                    _MR.flight_id == unnest.c.flight_id,
                    _MR.route_id.is_distinct_from(unnest.c.route_id),
                )
            )

    def upsert_routes(
        self,
        entries: Sequence[RouteEntry],
        *,
        flight_matches: Sequence[RouteFlightMatch] = (),
    ) -> tuple[int, int]:
        """Insert new routes without overwriting existing review status or notes.

        Returns ``(inserted_count, existing_count)``.
        """
        if not entries and not flight_matches:
            return 0, 0
        with self._database.session(write=True) as session:
            inserted, existing = self._insert_entries(session, entries)
            self._bind_flight_matches(session, flight_matches)
            if inserted or flight_matches:
                graph_ids = {e.graph_id for e in entries}
                if flight_matches and not graph_ids:
                    rids = list({m.route_id for m in flight_matches})
                    graph_ids.update(
                        session.scalars(
                            select(RouteLibraryRow.graph_id)
                            .distinct()
                            .where(RouteLibraryRow.route_id == any_(cast(rids, ARRAY(Text))))
                        ).all()
                    )
                mark_graph_stale(session, graph_ids, "routes_upserted")
            return inserted, existing

    def replace_candidates(
        self,
        graph_id: str,
        entries: Sequence[RouteEntry],
        *,
        flight_matches: Sequence[RouteFlightMatch] = (),
    ) -> tuple[int, int, int]:
        """Replace candidate routes for ``graph_id`` while preserving reviewed/manual ones.

        Runs in a single write transaction and returns
        ``(deleted_candidates, inserted_count, existing_count)``.
        """
        with self._database.session(write=True) as session:
            deleted_ids = session.scalars(
                delete(RouteLibraryRow)
                .where(
                    RouteLibraryRow.graph_id == graph_id,
                    RouteLibraryRow.status == RouteStatus.CANDIDATE.value,
                )
                .returning(RouteLibraryRow.route_id)
            ).all()
            inserted, existing = self._insert_entries(session, entries)
            self._bind_flight_matches(session, flight_matches)
            if deleted_ids or inserted or flight_matches:
                mark_graph_stale(session, [graph_id], "candidates_replaced")
            return len(deleted_ids), inserted, existing

    def get(self, route_id: str) -> RouteEntry | None:
        with self._database.session() as session:
            row = session.get(RouteLibraryRow, route_id)
            if row is None:
                return None
            counts = _flight_counts_for_routes(session, [route_id])
            return _row_to_entry(row, counts.get(route_id, 0))

    def get_many(
        self,
        route_ids: Sequence[str],
        *,
        graph_id: str | None = None,
    ) -> list[RouteEntry]:
        """Fetch multiple RouteEntries preserving input order for found IDs."""
        deduped = list(dict.fromkeys(route_ids))
        if not deduped:
            return []
        stmt = select(RouteLibraryRow).where(
            RouteLibraryRow.route_id == any_(cast(deduped, ARRAY(Text)))
        )
        if graph_id is not None:
            stmt = stmt.where(RouteLibraryRow.graph_id == graph_id)
        with self._database.session() as session:
            rows = session.scalars(stmt).all()
            counts = _flight_counts_for_routes(session, [row.route_id for row in rows])
            by_id = {row.route_id: _row_to_entry(row, counts.get(row.route_id, 0)) for row in rows}
            return [by_id[route_id] for route_id in deduped if route_id in by_id]

    def list_active_od_keys(self, graph_id: str) -> list[tuple[str, str, str]]:
        """Return distinct (movement, stand_ref, runway_ref) for non-rejected routes."""
        with self._database.session() as session:
            rows = session.execute(
                select(
                    RouteLibraryRow.movement,
                    RouteLibraryRow.stand_ref,
                    RouteLibraryRow.runway_ref,
                )
                .distinct()
                .where(
                    RouteLibraryRow.graph_id == graph_id,
                    RouteLibraryRow.status != RouteStatus.REJECTED.value,
                )
            ).all()
            return [(str(m), str(s), str(r)) for m, s, r in rows]

    def find_by_od(
        self,
        *,
        graph_id: str | None = None,
        movement: str | None = None,
        stand_ref: str | None = None,
        stand_refs: Sequence[str] | None = None,
        runway_ref: str | None = None,
        runway_refs: Sequence[str] | None = None,
        status: RouteStatus | str | None = None,
        anomaly_status: str | None = None,
        query: str = "",
    ) -> list[RouteEntry]:
        """Query routes by OD. Singular filters intersect with any supplied lists."""
        clauses = _build_route_clauses(
            graph_id=graph_id,
            movement=movement,
            stand_refs=stand_refs,
            runway_refs=runway_refs,
            status=status,
            anomaly_status=anomaly_status,
            query=query,
        )
        if clauses is None:
            return []
        if stand_ref is not None:
            clauses.append(RouteLibraryRow.stand_ref == normalize_stand_ref(stand_ref))
        if runway_ref is not None:
            clauses.append(RouteLibraryRow.runway_ref == normalize_runway_ref(runway_ref))
        fc = _flight_count_subquery(clauses)
        flight_count_expr = func.coalesce(fc.c.flight_count, 0)
        stmt = (
            select(RouteLibraryRow, flight_count_expr.label("flight_count"))
            .outerjoin(fc, fc.c.route_id == RouteLibraryRow.route_id)
            .where(*clauses)
            .order_by(
                RouteLibraryRow.movement,
                RouteLibraryRow.runway_ref,
                flight_count_expr.desc(),
                RouteLibraryRow.total_length_m,
                RouteLibraryRow.route_id,
            )
        )
        with self._database.session() as session:
            rows = session.execute(stmt).all()
            return [_row_to_entry(route_row, int(cnt)) for route_row, cnt in rows]

    def query_metadata_page(
        self,
        *,
        graph_id: str | None = None,
        movement: str | None = None,
        stand_refs: Sequence[str] | None = None,
        runway_refs: Sequence[str] | None = None,
        runway_interface_nodes: Sequence[str] = (),
        status: RouteStatus | str | None = None,
        anomaly_status: str | None = None,
        query: str = "",
        sort_by: str | None = None,
        sort_dir: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Page summaries and reuse graph-wide options while visibility is unchanged."""
        filter_clauses = _build_route_clauses(
            graph_id=graph_id,
            movement=movement,
            stand_refs=stand_refs,
            runway_refs=runway_refs,
            runway_interface_nodes=runway_interface_nodes,
            status=status,
            anomaly_status=anomaly_status,
            query=query,
        )

        fc = (
            _flight_count_subquery(filter_clauses or [], graph_id=graph_id)
            if sort_by == "flight_count" else None
        )
        flight_count_expr = func.coalesce(fc.c.flight_count, 0) if fc is not None else None
        order_by = _route_order_by(sort_by, sort_dir, flight_count_expr=flight_count_expr)
        with self._database.session() as session:
            count = (
                select(func.count()).select_from(RouteLibraryRow)
                .where(*filter_clauses).scalar_subquery()
                if filter_clauses is not None else literal(0)
            )
            total, snapshot = session.execute(select(count, snapshot_marker())).one()
            metadata = self._metadata.read(
                snapshot, lambda: self._load_metadata(session, graph_id), scope=graph_id
            )
            if filter_clauses is None:
                return {"items": [], "total": 0, **metadata}

            if total == 0 or offset >= total:
                items: list[dict[str, Any]] = []
            elif sort_by == "flight_count" and fc is not None and flight_count_expr is not None:
                page_rows = (
                    session.execute(
                        select(*_SUMMARY_COLUMNS, flight_count_expr.label("flight_count"))
                        .select_from(RouteLibraryRow)
                        .outerjoin(fc, fc.c.route_id == RouteLibraryRow.route_id)
                        .where(*filter_clauses)
                        .order_by(*order_by)
                        .limit(limit)
                        .offset(offset)
                    )
                    .mappings()
                    .all()
                )
                items = [_summary_mapping_to_dict(row) for row in page_rows]
            else:
                page_cte = (
                    select(*_SUMMARY_COLUMNS)
                    .where(*filter_clauses)
                    .order_by(*order_by)
                    .limit(limit)
                    .offset(offset)
                    .cte("page")
                )
                page_order = _route_order_by(
                    sort_by, sort_dir, row=aliased(RouteLibraryRow, page_cte)
                )
                fc_cte = (
                    select(
                        _MR.route_id.label("route_id"),
                        cast(func.count(), Integer).label("flight_count"),
                    )
                    .where(_MR.route_id.in_(select(page_cte.c.route_id)))
                    .group_by(_MR.route_id)
                    .cte("fc")
                )
                r = page_cte.c
                page_rows = (
                    session.execute(
                        select(
                            r.route_id,
                            r.graph_id,
                            r.movement,
                            r.stand_ref,
                            r.runway_ref,
                            r.runway_interface_node,
                            r.edge_count,
                            r.total_length_m,
                            func.coalesce(fc_cte.c.flight_count, 0).label("flight_count"),
                            r.status,
                            r.anomaly_status,
                            r.anomaly_reasons,
                            r.source,
                            r.note,
                            r.created_at,
                            r.updated_at,
                        )
                        .select_from(page_cte)
                        .outerjoin(fc_cte, fc_cte.c.route_id == r.route_id)
                        .order_by(*page_order)
                    )
                    .mappings()
                    .all()
                )
                items = [_summary_mapping_to_dict(row) for row in page_rows]

        return {"items": items, "total": total, **metadata}

    @staticmethod
    def _load_metadata(session: Session, graph_id: str | None) -> dict[str, Any]:
        route = RouteLibraryRow
        node = route.runway_interface_node
        stmt = select(
            func.array_agg(aggregate_order_by(route.stand_ref.distinct(), route.stand_ref)),
            func.array_agg(aggregate_order_by(route.runway_ref.distinct(), route.runway_ref)),
            func.array_agg(aggregate_order_by(node.distinct(), node)).filter(
                node.is_not(None), node != ""
            ),
            *(
                func.count().filter(route.status == status.value).label(status.value)
                for status in RouteStatus
            ),
        )
        if graph_id is not None:
            stmt = stmt.where(route.graph_id == graph_id)
        row = session.execute(stmt).one()
        return {
            "stand_options": list(row[0] or ()),
            "runway_options": list(row[1] or ()),
            "runway_interface_options": list(row[2] or ()),
            "status_counts": {status.value: row._mapping[status.value] for status in RouteStatus},
        }

    def query_route_ids(
        self,
        *,
        graph_id: str | None = None,
        movement: str | None = None,
        stand_refs: Sequence[str] | None = None,
        runway_refs: Sequence[str] | None = None,
        runway_interface_nodes: Sequence[str] = (),
        status: RouteStatus | str | None = None,
        anomaly_status: str | None = None,
        query: str = "",
    ) -> list[str]:
        """Return ordered route_ids matching filters directly from PostgreSQL."""
        clauses = _build_route_clauses(
            graph_id=graph_id,
            movement=movement,
            stand_refs=stand_refs,
            runway_refs=runway_refs,
            runway_interface_nodes=runway_interface_nodes,
            status=status,
            anomaly_status=anomaly_status,
            query=query,
        )
        if clauses is None:
            return []
        with self._database.session() as session:
            return list(
                session.scalars(
                    select(RouteLibraryRow.route_id)
                    .where(*clauses)
                    .order_by(*_route_order_by(None, None))
                ).all()
            )

    def save_anomalies(self, graph_id: str, reports: Sequence[RouteAnomalyReport]) -> None:
        """Persist a complete run atomically without touching manual review or its timestamp."""
        if not reports:
            return
        statement = text("""
            UPDATE public.route_library AS r
            SET anomaly_status = v.status, anomaly_reasons = v.reasons
            FROM jsonb_to_recordset(CAST(:results AS jsonb))
                AS v(route_id text, status text, reasons jsonb)
            WHERE r.graph_id = :graph_id AND r.route_id = v.route_id
              AND (r.anomaly_status, r.anomaly_reasons) IS DISTINCT FROM (v.status, v.reasons)
        """)
        with self._database.session(write=True) as session:
            for start in range(0, len(reports), BATCH_INSERT_SIZE):
                records = [
                    {
                        "route_id": r.route_id,
                        "status": r.status.value,
                        "reasons": r.reason_records(),
                    }
                    for r in reports[start : start + BATCH_INSERT_SIZE]
                ]
                session.execute(statement, {"graph_id": graph_id, "results": json.dumps(records)})
            mark_graph_stale(session, [graph_id], "anomalies_updated")

    def update_status(
        self,
        route_id: str,
        status: RouteStatus | str,
        *,
        note: str | None = None,
        clear_note: bool = False,
        graph_id: str | None = None,
    ) -> RouteEntry:
        """Update review status and note for an existing route."""
        normalized_status = RouteStatus(status).value
        now = datetime.now(timezone.utc)
        values: dict[str, Any] = {"status": normalized_status, "updated_at": now}
        if clear_note:
            values["note"] = None
        elif note is not None:
            values["note"] = note
        statement = update(RouteLibraryRow).where(RouteLibraryRow.route_id == route_id)
        if graph_id is not None:
            statement = statement.where(RouteLibraryRow.graph_id == graph_id)
        with self._database.session(write=True) as session:
            updated_row = session.scalar(statement.values(**values).returning(RouteLibraryRow))
            if updated_row is None:
                raise KeyError(f"Unknown route_id: {route_id!r}")
            counts = _flight_counts_for_routes(session, [route_id])
            mark_graph_stale(session, [updated_row.graph_id], "route_status_updated")
            return _row_to_entry(updated_row, counts.get(route_id, 0))

    def batch_update_status(
        self,
        route_ids: Sequence[str],
        status: RouteStatus | str | None,
        *,
        note: str | None = None,
        clear_note: bool = False,
        graph_id: str | None = None,
    ) -> list[str]:
        """Update review status for multiple routes in one write transaction."""
        deduped = list(dict.fromkeys(route_ids))
        if not deduped:
            return []
        normalized_status = RouteStatus(status).value if status is not None else None
        now = datetime.now(timezone.utc)
        values: dict[str, Any] = {"updated_at": now}
        if normalized_status is not None:
            values["status"] = normalized_status
        if clear_note:
            values["note"] = None
        elif note is not None:
            values["note"] = note
        statement = update(RouteLibraryRow).where(
            RouteLibraryRow.route_id == any_(cast(deduped, ARRAY(Text)))
        )
        if graph_id is not None:
            statement = statement.where(RouteLibraryRow.graph_id == graph_id)
        with self._database.session(write=True) as session:
            updated_rows = session.execute(
                statement.values(**values).returning(
                    RouteLibraryRow.route_id, RouteLibraryRow.graph_id
                )
            ).all()
            updated_set = {rid for rid, _ in updated_rows}
            if updated_rows:
                mark_graph_stale(session, {gid for _, gid in updated_rows}, "route_status_updated")
            return [route_id for route_id in deduped if route_id in updated_set]
