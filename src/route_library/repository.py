"""PostgreSQL persistence and OD-indexed queries for public.route_library."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from datetime import datetime, timezone
from typing import Any

from db import DatabaseSession, PostgresConnection

from .models import (
    RouteEntry,
    RouteFlightMatch,
    RouteSource,
    RouteStatus,
    deserialize_edges,
    normalize_movement,
    normalize_runway_ref,
    normalize_stand_ref,
)

ROUTE_LIBRARY_TABLE = "public.route_library"
ROUTE_FLIGHT_MATCHES_TABLE = "public.route_flight_matches"
ROUTE_LIBRARY_COLUMNS = (
    "route_id",
    "graph_id",
    "movement",
    "stand_ref",
    "runway_ref",
    "runway_interface_node",
    "edges_json",
    "edge_count",
    "total_length_m",
    "flight_count",
    "status",
    "source",
    "note",
    "created_at",
    "updated_at",
)
ROUTE_LIBRARY_SUMMARY_COLUMNS = (
    "route_id",
    "graph_id",
    "movement",
    "stand_ref",
    "runway_ref",
    "runway_interface_node",
    "edge_count",
    "total_length_m",
    "flight_count",
    "status",
    "source",
    "note",
    "created_at",
    "updated_at",
)
BATCH_INSERT_SIZE = 1000
ROUTE_SORT_COLUMNS: dict[str, str] = {
    "flight_count": "flight_count",
    "total_length_m": "total_length_m",
    "edge_count": "edge_count",
}
DEFAULT_ROUTE_ORDER_BY = "movement, stand_ref, runway_ref, total_length_m, route_id"


def _route_order_by(sort_by: str | None, sort_dir: str | None) -> str:
    if sort_by is None:
        return DEFAULT_ROUTE_ORDER_BY
    column = ROUTE_SORT_COLUMNS.get(sort_by)
    if column is None:
        raise ValueError(f"Unsupported route sort_by: {sort_by!r}")
    direction = (sort_dir or "desc").lower()
    if direction not in {"asc", "desc"}:
        raise ValueError(f"Unsupported sort_dir: {sort_dir!r}")
    return f"{column} {direction.upper()}, {DEFAULT_ROUTE_ORDER_BY}"


def _row_to_entry(row: Mapping[str, Any]) -> RouteEntry:
    return RouteEntry(
        route_id=str(row["route_id"]),
        graph_id=str(row["graph_id"]),
        movement=str(row["movement"]),
        stand_ref=str(row["stand_ref"]),
        runway_ref=str(row["runway_ref"]),
        runway_interface_node=str(row["runway_interface_node"]),
        edges=deserialize_edges(str(row["edges_json"])),
        edge_count=int(row["edge_count"]),
        total_length_m=float(row["total_length_m"]),
        flight_count=int(row["flight_count"]),
        status=RouteStatus(str(row["status"])),
        source=RouteSource(str(row["source"])),
        note=str(row["note"]) if row["note"] is not None else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class RouteLibraryRepository:
    """Own idempotent inserts, review updates, and OD-indexed lookups."""

    def __init__(self, database: PostgresConnection) -> None:
        self._database = database

    def _insert_entries(
        self,
        connection: Any,
        entries: Sequence[RouteEntry],
    ) -> tuple[int, int]:
        if not entries:
            return 0, 0
        deduped = list({entry.route_id: entry for entry in entries}.values())
        now = datetime.now(timezone.utc)
        inserted = 0
        existing = 0
        columns = ", ".join(ROUTE_LIBRARY_COLUMNS)
        for offset in range(0, len(deduped), BATCH_INSERT_SIZE):
            chunk = deduped[offset : offset + BATCH_INSERT_SIZE]
            rows = connection.execute(
                f"""
                INSERT INTO {ROUTE_LIBRARY_TABLE} ({columns})
                SELECT * FROM UNNEST(
                    CAST(:route_ids AS TEXT[]),
                    CAST(:graph_ids AS TEXT[]),
                    CAST(:movements AS TEXT[]),
                    CAST(:stand_refs AS TEXT[]),
                    CAST(:runway_refs AS TEXT[]),
                    CAST(:interface_nodes AS TEXT[]),
                    CAST(:edges_jsons AS TEXT[]),
                    CAST(:edge_counts AS INTEGER[]),
                    CAST(:total_lengths AS DOUBLE PRECISION[]),
                    CAST(:flight_counts AS INTEGER[]),
                    CAST(:statuses AS TEXT[]),
                    CAST(:sources AS TEXT[]),
                    CAST(:notes AS TEXT[]),
                    CAST(:created_ats AS TIMESTAMPTZ[]),
                    CAST(:updated_ats AS TIMESTAMPTZ[])
                )
                ON CONFLICT (route_id) DO NOTHING
                RETURNING route_id
                """,
                {
                    "route_ids": [e.route_id for e in chunk],
                    "graph_ids": [e.graph_id for e in chunk],
                    "movements": [e.movement for e in chunk],
                    "stand_refs": [e.stand_ref for e in chunk],
                    "runway_refs": [e.runway_ref for e in chunk],
                    "interface_nodes": [e.runway_interface_node for e in chunk],
                    "edges_jsons": [e.edges_json for e in chunk],
                    "edge_counts": [e.edge_count for e in chunk],
                    "total_lengths": [e.total_length_m for e in chunk],
                    "flight_counts": [e.flight_count for e in chunk],
                    "statuses": [e.status.value for e in chunk],
                    "sources": [e.source.value for e in chunk],
                    "notes": [e.note for e in chunk],
                    "created_ats": [e.created_at or now for e in chunk],
                    "updated_ats": [e.updated_at or now for e in chunk],
                },
            ).fetchall()
            chunk_inserted = len(rows)
            inserted += chunk_inserted
            existing += len(chunk) - chunk_inserted
        return inserted, existing

    def _insert_flight_matches(
        self,
        connection: Any,
        flight_matches: Sequence[RouteFlightMatch],
    ) -> None:
        if not flight_matches:
            return
        deduped = list(
            {
                (item.route_id, item.movement, item.flight_id): item
                for item in flight_matches
            }.values()
        )
        incoming_route_ids = list(dict.fromkeys(item.route_id for item in deduped))
        incoming_pairs = list(dict.fromkeys((item.movement, item.flight_id) for item in deduped))
        removed_route_ids: list[str] = []
        for offset in range(0, len(incoming_pairs), BATCH_INSERT_SIZE):
            pair_chunk = incoming_pairs[offset : offset + BATCH_INSERT_SIZE]
            rows = connection.execute(
                f"""
                WITH incoming_graphs AS (
                    SELECT DISTINCT graph_id
                    FROM {ROUTE_LIBRARY_TABLE}
                    WHERE route_id = ANY(CAST(:incoming_route_ids AS TEXT[]))
                )
                DELETE FROM {ROUTE_FLIGHT_MATCHES_TABLE} AS rfm
                USING {ROUTE_LIBRARY_TABLE} AS rl,
                      incoming_graphs AS ig,
                      UNNEST(
                          CAST(:movements AS TEXT[]),
                          CAST(:flight_ids AS TEXT[])
                      ) AS target(movement, flight_id)
                WHERE rfm.route_id = rl.route_id
                  AND rl.graph_id = ig.graph_id
                  AND rfm.movement = target.movement
                  AND rfm.flight_id = target.flight_id
                RETURNING rfm.route_id
                """,
                {
                    "incoming_route_ids": incoming_route_ids,
                    "movements": [movement for movement, _ in pair_chunk],
                    "flight_ids": [flight_id for _, flight_id in pair_chunk],
                },
            ).fetchall()
            removed_route_ids.extend(str(row[0]) for row in rows)
        for offset in range(0, len(deduped), BATCH_INSERT_SIZE):
            chunk = deduped[offset : offset + BATCH_INSERT_SIZE]
            connection.execute(
                f"""
                INSERT INTO {ROUTE_FLIGHT_MATCHES_TABLE} (route_id, movement, flight_id)
                SELECT * FROM UNNEST(
                    CAST(:route_ids AS TEXT[]),
                    CAST(:movements AS TEXT[]),
                    CAST(:flight_ids AS TEXT[])
                )
                ON CONFLICT (route_id, movement, flight_id) DO NOTHING
                """,
                {
                    "route_ids": [item.route_id for item in chunk],
                    "movements": [item.movement for item in chunk],
                    "flight_ids": [item.flight_id for item in chunk],
                },
            )
        affected_route_ids = list(dict.fromkeys([*removed_route_ids, *incoming_route_ids]))
        self._sync_flight_counts(connection, affected_route_ids)

    def _sync_flight_counts(
        self,
        connection: Any,
        route_ids: Sequence[str],
    ) -> None:
        deduped = list(dict.fromkeys(route_ids))
        for offset in range(0, len(deduped), BATCH_INSERT_SIZE):
            chunk = deduped[offset : offset + BATCH_INSERT_SIZE]
            connection.execute(
                f"""
                UPDATE {ROUTE_LIBRARY_TABLE} AS r
                SET flight_count = COALESCE(counts.cnt, 0)
                FROM UNNEST(CAST(:route_ids AS TEXT[])) AS target(route_id)
                LEFT JOIN (
                    SELECT route_id, COUNT(*)::INTEGER AS cnt
                    FROM {ROUTE_FLIGHT_MATCHES_TABLE}
                    WHERE route_id = ANY(CAST(:route_ids AS TEXT[]))
                    GROUP BY route_id
                ) AS counts
                  ON counts.route_id = target.route_id
                WHERE r.route_id = target.route_id
                """,
                {"route_ids": chunk},
            )

    def remove_flight_matches(
        self,
        graph_id: str,
        pairs: Sequence[tuple[str, str]],
        *,
        connection: DatabaseSession | None = None,
    ) -> int:
        """Delete flight-route bindings for ``pairs`` in ``graph_id`` and resync flight_count."""
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return 0
        deleted = 0
        affected_route_ids: list[str] = []
        scope = (
            nullcontext(connection)
            if connection is not None
            else self._database.connection(write=True)
        )
        with scope as conn:
            for offset in range(0, len(deduped), BATCH_INSERT_SIZE):
                chunk = deduped[offset : offset + BATCH_INSERT_SIZE]
                rows = conn.execute(
                    f"""
                    DELETE FROM {ROUTE_FLIGHT_MATCHES_TABLE} AS rfm
                    USING {ROUTE_LIBRARY_TABLE} AS rl,
                          UNNEST(
                              CAST(:movements AS TEXT[]),
                              CAST(:flight_ids AS TEXT[])
                          ) AS target(movement, flight_id)
                    WHERE rfm.route_id = rl.route_id
                      AND rl.graph_id = :graph_id
                      AND rfm.movement = target.movement
                      AND rfm.flight_id = target.flight_id
                    RETURNING rfm.route_id
                    """,
                    {
                        "graph_id": graph_id,
                        "movements": [movement for movement, _ in chunk],
                        "flight_ids": [flight_id for _, flight_id in chunk],
                    },
                ).fetchall()
                deleted += len(rows)
                affected_route_ids.extend(str(row[0]) for row in rows)
            if affected_route_ids:
                self._sync_flight_counts(conn, affected_route_ids)
        return deleted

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
        with self._database.connection(write=True) as connection:
            inserted, existing = self._insert_entries(connection, entries)
            self._insert_flight_matches(connection, flight_matches)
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
        with self._database.connection(write=True) as connection:
            deleted_rows = connection.execute(
                f"DELETE FROM {ROUTE_LIBRARY_TABLE} "
                "WHERE graph_id = :graph_id AND status = :status "
                "RETURNING route_id",
                {"graph_id": graph_id, "status": RouteStatus.CANDIDATE.value},
            ).fetchall()
            inserted, existing = self._insert_entries(connection, entries)
            self._insert_flight_matches(connection, flight_matches)
            return len(deleted_rows), inserted, existing

    def get(
        self,
        route_id: str,
        *,
        connection: DatabaseSession | None = None,
    ) -> RouteEntry | None:
        columns = ", ".join(ROUTE_LIBRARY_COLUMNS)
        scope = (
            nullcontext(connection)
            if connection is not None
            else self._database.connection()
        )
        with scope as conn:
            row = conn.execute(
                f"SELECT {columns} FROM {ROUTE_LIBRARY_TABLE} WHERE route_id = :route_id",
                {"route_id": route_id},
            ).mappings().fetchone()
            return _row_to_entry(row) if row is not None else None

    def get_many(
        self,
        route_ids: Sequence[str],
        *,
        graph_id: str | None = None,
        connection: DatabaseSession | None = None,
    ) -> list[RouteEntry]:
        """Fetch multiple RouteEntries preserving input order for found IDs."""
        deduped = list(dict.fromkeys(route_ids))
        if not deduped:
            return []
        columns = ", ".join(ROUTE_LIBRARY_COLUMNS)
        clauses = ["route_id = ANY(CAST(:route_ids AS TEXT[]))"]
        params: dict[str, Any] = {"route_ids": deduped}
        if graph_id is not None:
            clauses.append("graph_id = :graph_id")
            params["graph_id"] = graph_id
        where = " AND ".join(clauses)
        scope = (
            nullcontext(connection)
            if connection is not None
            else self._database.connection()
        )
        with scope as conn:
            rows = conn.execute(
                f"SELECT {columns} FROM {ROUTE_LIBRARY_TABLE} WHERE {where}",
                params,
            ).mappings()
            by_id = {str(row["route_id"]): _row_to_entry(row) for row in rows}
            return [by_id[route_id] for route_id in deduped if route_id in by_id]

    def list_flight_ids(self, route_id: str) -> list[str]:
        """Return all deduplicated flight_ids recorded as matching ``route_id``."""
        with self._database.connection() as connection:
            rows = connection.execute(
                f"SELECT flight_id FROM {ROUTE_FLIGHT_MATCHES_TABLE} "
                "WHERE route_id = :route_id ORDER BY flight_id",
                {"route_id": route_id},
            ).fetchall()
            return [str(row[0]) for row in rows]

    def list_flight_matches(self, route_id: str) -> list[tuple[str, str]]:
        """Return all deduplicated ``(movement, flight_id)`` pairs matching ``route_id``."""
        with self._database.connection() as connection:
            rows = connection.execute(
                f"SELECT movement, flight_id FROM {ROUTE_FLIGHT_MATCHES_TABLE} "
                "WHERE route_id = :route_id ORDER BY movement, flight_id",
                {"route_id": route_id},
            ).fetchall()
            return [(str(row[0]), str(row[1])) for row in rows]

    def list_flight_matches_for_routes(
        self,
        route_ids: Sequence[str],
        *,
        connection: DatabaseSession | None = None,
    ) -> list[tuple[str, str, str]]:
        """Return ``(route_id, movement, flight_id)`` rows for multiple routes."""
        deduped = list(dict.fromkeys(route_ids))
        if not deduped:
            return []
        scope = (
            nullcontext(connection)
            if connection is not None
            else self._database.connection()
        )
        with scope as conn:
            rows = conn.execute(
                f"SELECT route_id, movement, flight_id FROM {ROUTE_FLIGHT_MATCHES_TABLE} "
                "WHERE route_id = ANY(CAST(:route_ids AS TEXT[])) "
                "ORDER BY route_id, movement, flight_id",
                {"route_ids": deduped},
            ).fetchall()
            return [(str(row[0]), str(row[1]), str(row[2])) for row in rows]

    def filter_flights_with_rejected_routes(
        self,
        pairs: Sequence[tuple[str, str]],
        *,
        graph_id: str | None = None,
        connection: DatabaseSession | None = None,
    ) -> set[tuple[str, str]]:
        """Return the subset of ``(movement, flight_id)`` still linked to any rejected route."""
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return set()
        still_rejected: set[tuple[str, str]] = set()
        graph_clause = " AND rl.graph_id = :graph_id" if graph_id is not None else ""
        scope = (
            nullcontext(connection)
            if connection is not None
            else self._database.connection()
        )
        with scope as conn:
            for offset in range(0, len(deduped), BATCH_INSERT_SIZE):
                chunk = deduped[offset : offset + BATCH_INSERT_SIZE]
                params: dict[str, Any] = {
                    "movements": [movement for movement, _ in chunk],
                    "flight_ids": [flight_id for _, flight_id in chunk],
                    "rejected_status": RouteStatus.REJECTED.value,
                }
                if graph_id is not None:
                    params["graph_id"] = graph_id
                rows = conn.execute(
                    f"""
                    SELECT DISTINCT rfm.movement, rfm.flight_id
                    FROM {ROUTE_FLIGHT_MATCHES_TABLE} AS rfm
                    JOIN {ROUTE_LIBRARY_TABLE} AS rl
                      ON rl.route_id = rfm.route_id
                    JOIN UNNEST(
                        CAST(:movements AS TEXT[]),
                        CAST(:flight_ids AS TEXT[])
                    ) AS target(movement, flight_id)
                      ON rfm.movement = target.movement
                     AND rfm.flight_id = target.flight_id
                    WHERE rl.status = :rejected_status{graph_clause}
                    """,
                    params,
                ).fetchall()
                still_rejected.update((str(row[0]), str(row[1])) for row in rows)
        return still_rejected

    def list_active_od_keys(
        self,
        graph_id: str,
    ) -> list[tuple[str, str, str]]:
        """Return distinct (movement, stand_ref, runway_ref) for non-rejected routes."""
        with self._database.connection() as connection:
            rows = connection.execute(
                f"SELECT DISTINCT movement, stand_ref, runway_ref FROM {ROUTE_LIBRARY_TABLE} "
                "WHERE graph_id = :graph_id AND status <> :rejected_status",
                {"graph_id": graph_id, "rejected_status": RouteStatus.REJECTED.value},
            ).fetchall()
            return [(str(row[0]), str(row[1]), str(row[2])) for row in rows]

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
        exclude_rejected: bool = False,
        query: str = "",
    ) -> list[RouteEntry]:
        """Query routes using the (graph_id, movement, stand_ref, runway_ref) index."""
        clauses: list[str] = []
        params: dict[str, Any] = {}
        if graph_id is not None:
            clauses.append("graph_id = :graph_id")
            params["graph_id"] = graph_id
        if movement is not None:
            clauses.append("movement = :movement")
            params["movement"] = normalize_movement(movement)
        if stand_refs is not None:
            normalized_stands = list(dict.fromkeys(normalize_stand_ref(ref) for ref in stand_refs))
            if not normalized_stands:
                return []
            clauses.append("stand_ref = ANY(CAST(:stand_refs AS TEXT[]))")
            params["stand_refs"] = normalized_stands
        elif stand_ref is not None:
            clauses.append("stand_ref = :stand_ref")
            params["stand_ref"] = normalize_stand_ref(stand_ref)
        if runway_refs is not None:
            normalized_runways = list(
                dict.fromkeys(
                    normalize_runway_ref(raw) for raw in runway_refs if raw.strip()
                )
            )
            if not normalized_runways:
                return []
            clauses.append("runway_ref = ANY(CAST(:runway_refs AS TEXT[]))")
            params["runway_refs"] = normalized_runways
        elif runway_ref is not None:
            clauses.append("runway_ref = :runway_ref")
            params["runway_ref"] = normalize_runway_ref(runway_ref)
        if status is not None:
            clauses.append("status = :status")
            params["status"] = RouteStatus(status).value
        elif exclude_rejected:
            clauses.append("status <> :rejected_status")
            params["rejected_status"] = RouteStatus.REJECTED.value
        search = query.strip().casefold()
        if search:
            clauses.append(
                "("
                "strpos(lower(route_id), :search) > 0 "
                "OR strpos(lower(stand_ref), :search) > 0 "
                "OR strpos(lower(COALESCE(runway_ref, '')), :search) > 0 "
                "OR strpos(lower(runway_interface_node), :search) > 0 "
                "OR strpos(lower(COALESCE(note, '')), :search) > 0"
                ")"
            )
            params["search"] = search

        columns = ", ".join(ROUTE_LIBRARY_COLUMNS)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._database.connection() as connection:
            rows = connection.execute(
                f"SELECT {columns} FROM {ROUTE_LIBRARY_TABLE}{where} "
                "ORDER BY movement, runway_ref, "
                "flight_count DESC, total_length_m, route_id",
                params,
            ).mappings()
            return [_row_to_entry(row) for row in rows]

    @staticmethod
    def _summary_row_to_dict(row: Mapping[str, Any]) -> dict[str, Any]:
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
            "source": RouteSource(str(row["source"])).value,
            "note": str(row["note"]) if row["note"] is not None else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def query_metadata_page(
        self,
        *,
        graph_id: str | None = None,
        movement: str | None = None,
        stand_ref: str | None = None,
        stand_refs: Sequence[str] | None = None,
        runway_ref: str | None = None,
        runway_refs: Sequence[str] | None = None,
        runway_interface_node: str | None = None,
        status: RouteStatus | str | None = None,
        query: str = "",
        sort_by: str | None = None,
        sort_dir: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Filter, paginate, and summarize route metadata directly in PostgreSQL."""
        order_by = _route_order_by(sort_by, sort_dir)
        scope_clauses: list[str] = []
        scope_params: dict[str, Any] = {}
        if graph_id is not None:
            scope_clauses.append("graph_id = :graph_id")
            scope_params["graph_id"] = graph_id
        scope_where = f" WHERE {' AND '.join(scope_clauses)}" if scope_clauses else ""

        filter_clauses = list(scope_clauses)
        filter_params = dict(scope_params)
        if movement is not None:
            filter_clauses.append("movement = :movement")
            filter_params["movement"] = normalize_movement(movement)
        if stand_ref is not None:
            filter_clauses.append("stand_ref = :stand_ref")
            filter_params["stand_ref"] = normalize_stand_ref(stand_ref)
        if stand_refs is not None:
            normalized_stands = [normalize_stand_ref(item) for item in stand_refs]
            filter_clauses.append("stand_ref = ANY(CAST(:stand_refs AS TEXT[]))")
            filter_params["stand_refs"] = normalized_stands
        if runway_ref is not None:
            filter_clauses.append("runway_ref = :runway_ref")
            filter_params["runway_ref"] = normalize_runway_ref(runway_ref)
        if runway_refs is not None:
            normalized_runways = [normalize_runway_ref(item) for item in runway_refs]
            filter_clauses.append("runway_ref = ANY(CAST(:runway_refs AS TEXT[]))")
            filter_params["runway_refs"] = normalized_runways
        if runway_interface_node is not None:
            filter_clauses.append("runway_interface_node = :runway_interface_node")
            filter_params["runway_interface_node"] = runway_interface_node
        if status is not None:
            filter_clauses.append("status = :status")
            filter_params["status"] = RouteStatus(status).value
        search = query.strip().casefold()
        if search:
            filter_clauses.append(
                "("
                "strpos(lower(route_id), :search) > 0 "
                "OR strpos(lower(stand_ref), :search) > 0 "
                "OR strpos(lower(runway_ref), :search) > 0 "
                "OR strpos(lower(runway_interface_node), :search) > 0 "
                "OR strpos(lower(COALESCE(note, '')), :search) > 0"
                ")"
            )
            filter_params["search"] = search

        filter_where = f" WHERE {' AND '.join(filter_clauses)}" if filter_clauses else ""
        columns = ", ".join(ROUTE_LIBRARY_SUMMARY_COLUMNS)
        with self._database.connection() as connection:
            stand_options = [
                str(r[0])
                for r in connection.execute(
                    f"SELECT DISTINCT stand_ref FROM {ROUTE_LIBRARY_TABLE}{scope_where} "
                    "ORDER BY stand_ref",
                    scope_params,
                ).fetchall()
            ]
            runway_options = [
                str(r[0])
                for r in connection.execute(
                    f"SELECT DISTINCT runway_ref FROM {ROUTE_LIBRARY_TABLE}{scope_where} "
                    "ORDER BY runway_ref",
                    scope_params,
                ).fetchall()
            ]
            status_counts = {member.value: 0 for member in RouteStatus}
            for st_val, cnt in connection.execute(
                f"SELECT status, COUNT(*) FROM {ROUTE_LIBRARY_TABLE}{scope_where} GROUP BY status",
                scope_params,
            ).fetchall():
                status_counts[str(st_val)] = int(cnt)

            total_row = connection.execute(
                f"SELECT COUNT(*) FROM {ROUTE_LIBRARY_TABLE}{filter_where}",
                filter_params,
            ).fetchone()
            total = int(total_row[0]) if total_row is not None else 0

            page_rows = connection.execute(
                f"SELECT {columns} FROM {ROUTE_LIBRARY_TABLE}{filter_where} "
                f"ORDER BY {order_by} "
                "LIMIT :limit OFFSET :offset",
                {**filter_params, "limit": limit, "offset": offset},
            ).mappings()
            items = [self._summary_row_to_dict(row) for row in page_rows]

        return {
            "items": items,
            "total": total,
            "stand_options": stand_options,
            "runway_options": runway_options,
            "status_counts": status_counts,
        }

    def query_route_ids(
        self,
        *,
        graph_id: str | None = None,
        movement: str | None = None,
        stand_ref: str | None = None,
        stand_refs: Sequence[str] | None = None,
        runway_ref: str | None = None,
        runway_refs: Sequence[str] | None = None,
        runway_interface_node: str | None = None,
        status: RouteStatus | str | None = None,
        query: str = "",
    ) -> list[str]:
        """Return ordered route_ids matching filters directly from PostgreSQL."""
        filter_clauses: list[str] = []
        filter_params: dict[str, Any] = {}
        if graph_id is not None:
            filter_clauses.append("graph_id = :graph_id")
            filter_params["graph_id"] = graph_id
        if movement is not None:
            filter_clauses.append("movement = :movement")
            filter_params["movement"] = normalize_movement(movement)
        if stand_ref is not None:
            filter_clauses.append("stand_ref = :stand_ref")
            filter_params["stand_ref"] = normalize_stand_ref(stand_ref)
        if stand_refs is not None:
            normalized_stands = [normalize_stand_ref(item) for item in stand_refs]
            filter_clauses.append("stand_ref = ANY(CAST(:stand_refs AS TEXT[]))")
            filter_params["stand_refs"] = normalized_stands
        if runway_ref is not None:
            filter_clauses.append("runway_ref = :runway_ref")
            filter_params["runway_ref"] = normalize_runway_ref(runway_ref)
        if runway_refs is not None:
            normalized_runways = [normalize_runway_ref(item) for item in runway_refs]
            filter_clauses.append("runway_ref = ANY(CAST(:runway_refs AS TEXT[]))")
            filter_params["runway_refs"] = normalized_runways
        if runway_interface_node is not None:
            filter_clauses.append("runway_interface_node = :runway_interface_node")
            filter_params["runway_interface_node"] = runway_interface_node
        if status is not None:
            filter_clauses.append("status = :status")
            filter_params["status"] = RouteStatus(status).value
        search = query.strip().casefold()
        if search:
            filter_clauses.append(
                "("
                "strpos(lower(route_id), :search) > 0 "
                "OR strpos(lower(stand_ref), :search) > 0 "
                "OR strpos(lower(runway_ref), :search) > 0 "
                "OR strpos(lower(runway_interface_node), :search) > 0 "
                "OR strpos(lower(COALESCE(note, '')), :search) > 0"
                ")"
            )
            filter_params["search"] = search
        filter_where = f" WHERE {' AND '.join(filter_clauses)}" if filter_clauses else ""
        with self._database.connection() as connection:
            rows = connection.execute(
                f"SELECT route_id FROM {ROUTE_LIBRARY_TABLE}{filter_where} "
                f"ORDER BY {DEFAULT_ROUTE_ORDER_BY}",
                filter_params,
            ).fetchall()
            return [str(row[0]) for row in rows]

    def update_status(
        self,
        route_id: str,
        status: RouteStatus | str,
        *,
        note: str | None = None,
        connection: DatabaseSession | None = None,
    ) -> RouteEntry:
        """Update review status and note for an existing route."""
        normalized_status = RouteStatus(status).value
        now = datetime.now(timezone.utc)
        columns = ", ".join(ROUTE_LIBRARY_COLUMNS)
        scope = (
            nullcontext(connection)
            if connection is not None
            else self._database.connection(write=True)
        )
        with scope as conn:
            row = conn.execute(
                f"UPDATE {ROUTE_LIBRARY_TABLE} "
                "SET status = :status, note = :note, updated_at = :updated_at "
                "WHERE route_id = :route_id "
                f"RETURNING {columns}",
                {
                    "status": normalized_status,
                    "note": note,
                    "updated_at": now,
                    "route_id": route_id,
                },
            ).mappings().fetchone()
            if row is None:
                raise KeyError(f"Unknown route_id: {route_id!r}")
            return _row_to_entry(row)

    def batch_update_status(
        self,
        route_ids: Sequence[str],
        status: RouteStatus | str,
        *,
        note: str | None = None,
        connection: DatabaseSession | None = None,
    ) -> list[str]:
        """Update review status for multiple routes in one write transaction."""
        deduped = list(dict.fromkeys(route_ids))
        if not deduped:
            return []
        normalized_status = RouteStatus(status).value
        now = datetime.now(timezone.utc)
        scope = (
            nullcontext(connection)
            if connection is not None
            else self._database.connection(write=True)
        )
        with scope as conn:
            rows = conn.execute(
                f"UPDATE {ROUTE_LIBRARY_TABLE} "
                "SET status = :status, "
                "note = COALESCE(:note, note), "
                "updated_at = :updated_at "
                "WHERE route_id = ANY(CAST(:route_ids AS TEXT[])) "
                "RETURNING route_id",
                {
                    "status": normalized_status,
                    "note": note,
                    "updated_at": now,
                    "route_ids": deduped,
                },
            ).fetchall()
            updated_set = {str(row[0]) for row in rows}
            return [route_id for route_id in deduped if route_id in updated_set]

    def delete(self, route_id: str) -> bool:
        with self._database.connection(write=True) as connection:
            row = connection.execute(
                f"DELETE FROM {ROUTE_LIBRARY_TABLE} "
                "WHERE route_id = :route_id "
                "RETURNING route_id",
                {"route_id": route_id},
            ).fetchone()
            return row is not None
