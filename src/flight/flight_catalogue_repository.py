"""Flight catalogue, SQL pagination, and validation-cohort queries (PostgreSQL)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from db import PostgresConnection

from .keys import split_flight_keys
from .models import FlightSummary

STAND_COLUMNS = {
    "departure": ("flights", "dep_stand_position"),
    "arrival": ("flights", "arr_stand_position"),
}
BEIJING = "Asia/Shanghai"

_EFFECTIVE_STAND_SQL = "f.stand"
_EFFECTIVE_STAND_COUNT_SQL = "f.stand_count"
_EFFECTIVE_RUNWAY_SQL = (
    "NULLIF(BTRIM(CASE WHEN f.movement = 'departure' THEN f.org_runway "
    "WHEN f.movement = 'arrival' THEN f.dst_runway ELSE NULL END), '')"
)


def _key_membership_sql(prefix: str, keys: Sequence[str], params: dict[str, Any]) -> str:
    movements, flight_ids = split_flight_keys(keys)
    if not movements:
        return "FALSE"
    m_param = f"{prefix}_m"
    id_param = f"{prefix}_id"
    params[m_param] = movements
    params[id_param] = flight_ids
    return (
        f"EXISTS (SELECT 1 FROM UNNEST(CAST(:{m_param} AS TEXT[]), CAST(:{id_param} AS TEXT[])) "
        f"AS _k(_m, _id) WHERE _k._m = f.movement AND _k._id = f.flight_id)"
    )
FLIGHT_SORT_COLUMNS: dict[str, str] = {
    "point_count": "f.point_count",
    "effective_point_count": "f.effective_point_count",
    "start_time": "f.start_time",
}
DEFAULT_FLIGHT_ORDER_BY = "f.movement, f.flight_id"


def _flight_order_by(sort_by: str | None, sort_dir: str | None) -> str:
    if sort_by is None:
        return DEFAULT_FLIGHT_ORDER_BY
    column = FLIGHT_SORT_COLUMNS.get(sort_by)
    if column is None:
        raise ValueError(f"Unsupported flight sort_by: {sort_by!r}")
    direction = (sort_dir or "desc").lower()
    if direction not in {"asc", "desc"}:
        raise ValueError(f"Unsupported sort_dir: {sort_dir!r}")
    return f"{column} {direction.upper()}, {DEFAULT_FLIGHT_ORDER_BY}"


def _row_to_summary(row: tuple[Any, ...]) -> FlightSummary:
    (
        direction,
        identifier,
        number,
        numbers,
        start,
        end,
        points,
        effective_points,
        stand,
        count,
        runway,
    ) = row
    return FlightSummary(
        movement=str(direction),
        flight_id=str(identifier),
        flight_number=str(number) if numbers == 1 and number is not None else None,
        number_count=int(numbers),
        start_time=start.astimezone(timezone.utc),
        end_time=end.astimezone(timezone.utc),
        point_count=int(points),
        stand_position=str(stand) if count <= 1 and stand is not None else None,
        stand_count=int(count),
        runway=str(runway) if runway is not None else None,
        effective_point_count=int(effective_points),
    )


@dataclass(frozen=True, slots=True)
class FlightSuccessFilter:
    graph_id: str
    successful_keys: tuple[str, ...]
    overridden_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FlightMatchStatusFilter:
    """SQL-pushed match status / failure_type filter with in-memory overrides."""

    graph_id: str
    status: str | None = None
    failure_type: str | None = None
    matched_memory_keys: tuple[str, ...] = ()
    overridden_keys: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CataloguePageRow:
    flight_key: str
    summary: FlightSummary
    is_issue: bool
    issue_reason: str | None
    match_public: dict[str, Any] | None


def _build_match_status_clause(
    flt: FlightMatchStatusFilter,
    params: dict[str, Any],
) -> str:
    if flt.status in {"queued", "matching"}:
        return _key_membership_sql("ms_mem", flt.matched_memory_keys, params)

    params["ms_graph_id"] = flt.graph_id
    if flt.failure_type is not None:
        persisted = (
            "EXISTS (SELECT 1 FROM public.flight_match_results m "
            "WHERE m.graph_id = :ms_graph_id AND m.status = 'failed' "
            "AND m.failure_type = :ms_failure_type "
            "AND m.movement = f.movement AND m.flight_id = f.flight_id)"
        )
        params["ms_failure_type"] = flt.failure_type
    elif flt.status == "unmatched":
        persisted = (
            "NOT EXISTS (SELECT 1 FROM public.flight_match_results m "
            "WHERE m.graph_id = :ms_graph_id "
            "AND m.movement = f.movement AND m.flight_id = f.flight_id)"
        )
    elif flt.status in {"success", "failed"}:
        persisted = (
            "EXISTS (SELECT 1 FROM public.flight_match_results m "
            "WHERE m.graph_id = :ms_graph_id AND m.status = :ms_status "
            "AND m.movement = f.movement AND m.flight_id = f.flight_id)"
        )
        params["ms_status"] = flt.status
    else:
        return "TRUE"

    expr = persisted
    if flt.overridden_keys:
        overridden_sql = _key_membership_sql("ms_ovr", flt.overridden_keys, params)
        if overridden_sql != "FALSE":
            expr = f"({expr} AND NOT {overridden_sql})"
    if flt.matched_memory_keys:
        mem_sql = _key_membership_sql("ms_mem", flt.matched_memory_keys, params)
        if mem_sql != "FALSE":
            expr = f"({expr} OR {mem_sql})"
    return expr


def _build_filter_where(
    *,
    movement: str | None = None,
    query: str = "",
    route_id: str | None = None,
    min_points: int = 0,
    max_points: int | None = None,
    stands: tuple[str, ...] = (),
    valid_stands: Sequence[str] | None = None,
    runways: tuple[str, ...] = (),
    start_date: date | None = None,
    end_date: date | None = None,
    issues_only: bool = False,
    rejected_route_graph_id: str | None = None,
    match_success: FlightSuccessFilter | None = None,
    match_status_filter: FlightMatchStatusFilter | None = None,
    include_keys: Sequence[str] | None = None,
    exclude_keys: Sequence[str] | None = None,
    display_timezone: str = BEIJING,
) -> tuple[str, dict[str, Any]]:
    clauses = [
        "f.start_time IS NOT NULL",
        "f.end_time IS NOT NULL",
        "f.point_count >= :min_points",
    ]
    params: dict[str, Any] = {
        "min_points": min_points,
    }
    if movement:
        clauses.append("f.movement = :movement")
        params["movement"] = movement
    if max_points is not None:
        clauses.append("f.point_count <= :max_points")
        params["max_points"] = max_points
    search = query.strip().lower()
    if search:
        clauses.append(
            "(strpos(lower(f.flight_id), :search) > 0 "
            "OR (f.number_count = 1 AND f.number IS NOT NULL "
            "AND strpos(lower(f.number), :search) > 0))"
        )
        params["search"] = search
    if stands:
        non_empty_stands = [item for item in stands if item != ""]
        include_empty_stand = any(item == "" for item in stands)
        if include_empty_stand and non_empty_stands:
            stand_clause = (
                f"({_EFFECTIVE_STAND_SQL} IS NULL OR {_EFFECTIVE_STAND_SQL} = ANY(:stands))"
            )
            params["stands"] = non_empty_stands
        elif include_empty_stand:
            stand_clause = f"{_EFFECTIVE_STAND_SQL} IS NULL"
        else:
            stand_clause = f"{_EFFECTIVE_STAND_SQL} = ANY(:stands)"
            params["stands"] = non_empty_stands
        clauses.append(f"({_EFFECTIVE_STAND_COUNT_SQL}) <= 1 AND {stand_clause}")
    if valid_stands is not None:
        if valid_stands:
            clauses.append(
                f"(({_EFFECTIVE_STAND_COUNT_SQL}) > 1 "
                f"OR ({_EFFECTIVE_STAND_SQL} IS NOT NULL "
                f"AND NOT ({_EFFECTIVE_STAND_SQL} = ANY(:valid_stands))))"
            )
            params["valid_stands"] = list(valid_stands)
        else:
            clauses.append(
                f"(({_EFFECTIVE_STAND_COUNT_SQL}) > 1 OR {_EFFECTIVE_STAND_SQL} IS NOT NULL)"
            )
    if runways:
        clauses.append(f"COALESCE({_EFFECTIVE_RUNWAY_SQL}, '') = ANY(:runways)")
        params["runways"] = list(runways)
    if start_date is not None:
        start_ts = datetime.combine(start_date, time.min, ZoneInfo(display_timezone))
        clauses.append("f.start_time >= :start_ts")
        params["start_ts"] = start_ts.astimezone(timezone.utc)
    if end_date is not None:
        end_ts_exclusive = datetime.combine(
            end_date + timedelta(days=1), time.min, ZoneInfo(display_timezone)
        )
        clauses.append("f.start_time < :end_ts_exclusive")
        params["end_ts_exclusive"] = end_ts_exclusive.astimezone(timezone.utc)
    cleaned_route_id = route_id.strip() if route_id else ""
    if cleaned_route_id:
        clauses.append(
            "EXISTS (SELECT 1 FROM public.flight_match_results m "
            "WHERE m.route_id = :route_id "
            "AND m.movement = f.movement AND m.flight_id = f.flight_id)"
        )
        params["route_id"] = cleaned_route_id
    if issues_only:
        clauses.append(
            "EXISTS (SELECT 1 FROM public.match_issues mi "
            "WHERE mi.movement = f.movement AND mi.flight_id = f.flight_id)"
        )
    if rejected_route_graph_id is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM public.flight_match_results m "
            "JOIN public.route_library r ON r.route_id = m.route_id "
            "WHERE m.graph_id = :rejected_route_graph_id "
            "AND m.movement = f.movement AND m.flight_id = f.flight_id "
            "AND r.status = 'rejected')"
        )
        params["rejected_route_graph_id"] = rejected_route_graph_id
    if match_success is not None:
        persisted_success = (
            "EXISTS (SELECT 1 FROM public.flight_match_results m "
            "WHERE m.graph_id = :match_graph_id AND m.status = 'success' "
            "AND m.movement = f.movement AND m.flight_id = f.flight_id)"
        )
        params["match_graph_id"] = match_success.graph_id
        if match_success.overridden_keys:
            ovr_sql = _key_membership_sql("succ_ovr", match_success.overridden_keys, params)
            if ovr_sql != "FALSE":
                persisted_success = f"({persisted_success} AND NOT {ovr_sql})"
        if match_success.successful_keys:
            succ_sql = _key_membership_sql("succ_mem", match_success.successful_keys, params)
            if succ_sql != "FALSE":
                persisted_success = f"({persisted_success} OR {succ_sql})"
        clauses.append(persisted_success)
    if match_status_filter is not None:
        clauses.append(_build_match_status_clause(match_status_filter, params))
    if include_keys is not None:
        clauses.append(_key_membership_sql("inc", include_keys, params))
    if exclude_keys:
        exc_sql = _key_membership_sql("exc", exclude_keys, params)
        if exc_sql != "FALSE":
            clauses.append(f"NOT {exc_sql}")
    return " AND ".join(clauses), params


class FlightCatalogueRepository:
    def __init__(self, database: PostgresConnection) -> None:
        self._database = database

    def dataset_stats(self, *, display_timezone: str = BEIJING) -> dict[str, Any]:
        """Compute lightweight dataset bounds and distinct stand options in PostgreSQL."""
        with self._database.connection() as connection:
            stats_row = connection.execute(
                """
                SELECT
                    COUNT(*) AS total_flights,
                    COALESCE(MAX(point_count), 0) AS max_points,
                    MIN((start_time AT TIME ZONE :display_zone)::date) AS min_date,
                    MAX((start_time AT TIME ZONE :display_zone)::date) AS max_date
                FROM public.flights
                WHERE start_time IS NOT NULL AND end_time IS NOT NULL
                """,
                {"display_zone": display_timezone},
            ).fetchone()
            stand_rows = connection.execute(
                f"""
                SELECT DISTINCT {_EFFECTIVE_STAND_SQL} AS stand
                FROM public.flights f
                WHERE f.start_time IS NOT NULL
                  AND f.end_time IS NOT NULL
                  AND ({_EFFECTIVE_STAND_COUNT_SQL}) <= 1
                  AND ({_EFFECTIVE_STAND_SQL}) IS NOT NULL
                ORDER BY stand
                """
            ).fetchall()
            runway_rows = connection.execute(
                f"""
                SELECT DISTINCT {_EFFECTIVE_RUNWAY_SQL} AS runway
                FROM public.flights f
                WHERE f.start_time IS NOT NULL
                  AND f.end_time IS NOT NULL
                  AND ({_EFFECTIVE_RUNWAY_SQL}) IS NOT NULL
                ORDER BY runway
                """
            ).fetchall()

        total, max_points, min_date, max_date = (
            stats_row if stats_row is not None else (0, 0, None, None)
        )
        return {
            "total_flights": int(total),
            "dataset_max_points": int(max_points),
            "dataset_min_date": min_date.isoformat() if min_date is not None else None,
            "dataset_max_date": max_date.isoformat() if max_date is not None else None,
            "stand_options": [str(row[0]) for row in stand_rows],
            "runway_options": [str(row[0]) for row in runway_rows],
        }

    def distinct_stands(self) -> list[str]:
        """Return sorted distinct non-null stand values using idx_flights_stand."""
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT DISTINCT {_EFFECTIVE_STAND_SQL} AS stand
                FROM public.flights f
                WHERE f.start_time IS NOT NULL
                  AND f.end_time IS NOT NULL
                  AND ({_EFFECTIVE_STAND_COUNT_SQL}) <= 1
                  AND ({_EFFECTIVE_STAND_SQL}) IS NOT NULL
                ORDER BY stand
                """
            ).fetchall()
        return [str(row[0]) for row in rows]

    def get_by_keys(self, flight_keys: Sequence[str]) -> dict[str, FlightSummary]:
        """Resolve flight summaries by flight_key via UNIQUE (movement, flight_id)."""
        movements, flight_ids = split_flight_keys(flight_keys)
        if not movements:
            return {}
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT
                    f.movement,
                    f.flight_id,
                    f.number,
                    f.number_count,
                    f.start_time,
                    f.end_time,
                    f.point_count,
                    f.effective_point_count,
                    {_EFFECTIVE_STAND_SQL} AS stand,
                    {_EFFECTIVE_STAND_COUNT_SQL} AS effective_stand_count,
                    {_EFFECTIVE_RUNWAY_SQL} AS runway
                FROM public.flights f
                JOIN UNNEST(
                    CAST(:movements AS TEXT[]),
                    CAST(:flight_ids AS TEXT[])
                ) AS _k(_m, _id)
                  ON f.movement = _k._m AND f.flight_id = _k._id
                WHERE f.start_time IS NOT NULL
                  AND f.end_time IS NOT NULL
                """,
                {"movements": movements, "flight_ids": flight_ids},
            ).fetchall()
        return {f"{row[0]}:{row[1]}": _row_to_summary(row) for row in rows}

    def query_page(
        self,
        *,
        movement: str | None = None,
        query: str = "",
        route_id: str | None = None,
        min_points: int = 0,
        max_points: int | None = None,
        stands: tuple[str, ...] = (),
        valid_stands: Sequence[str] | None = None,
        runways: tuple[str, ...] = (),
        start_date: date | None = None,
        end_date: date | None = None,
        issues_only: bool = False,
        rejected_route_graph_id: str | None = None,
        match_success: FlightSuccessFilter | None = None,
        match_status_filter: FlightMatchStatusFilter | None = None,
        include_keys: Sequence[str] | None = None,
        exclude_keys: Sequence[str] | None = None,
        display_timezone: str = BEIJING,
        sort_by: str | None = None,
        sort_dir: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[tuple[str, FlightSummary]], int]:
        """Filter and paginate flights directly in PostgreSQL."""
        order_by = _flight_order_by(sort_by, sort_dir)
        if include_keys is not None and len(include_keys) == 0:
            return [], 0
        where_sql, params = _build_filter_where(
            movement=movement,
            query=query,
            route_id=route_id,
            min_points=min_points,
            max_points=max_points,
            stands=stands,
            valid_stands=valid_stands,
            runways=runways,
            start_date=start_date,
            end_date=end_date,
            issues_only=issues_only,
            rejected_route_graph_id=rejected_route_graph_id,
            match_success=match_success,
            match_status_filter=match_status_filter,
            include_keys=include_keys,
            exclude_keys=exclude_keys,
            display_timezone=display_timezone,
        )
        with self._database.connection() as connection:
            total_row = connection.execute(
                f"SELECT COUNT(*) FROM public.flights f WHERE {where_sql}",
                params,
            ).fetchone()
            total = int(total_row[0]) if total_row is not None else 0
            if total == 0 or offset >= total:
                return [], total
            rows = connection.execute(
                f"""
                SELECT
                    f.movement,
                    f.flight_id,
                    f.number,
                    f.number_count,
                    f.start_time,
                    f.end_time,
                    f.point_count,
                    f.effective_point_count,
                    {_EFFECTIVE_STAND_SQL} AS stand,
                    {_EFFECTIVE_STAND_COUNT_SQL} AS effective_stand_count,
                    {_EFFECTIVE_RUNWAY_SQL} AS runway
                FROM public.flights f
                WHERE {where_sql}
                ORDER BY {order_by}
                LIMIT :limit OFFSET :offset
                """,
                {**params, "limit": limit, "offset": offset},
            ).fetchall()
        return [(f"{row[0]}:{row[1]}", _row_to_summary(row)) for row in rows], total

    def query_catalogue_page(
        self,
        *,
        result_graph_id: str,
        movement: str | None = None,
        query: str = "",
        route_id: str | None = None,
        min_points: int = 0,
        max_points: int | None = None,
        stands: tuple[str, ...] = (),
        valid_stands: Sequence[str] | None = None,
        runways: tuple[str, ...] = (),
        start_date: date | None = None,
        end_date: date | None = None,
        issues_only: bool = False,
        rejected_route_graph_id: str | None = None,
        match_success: FlightSuccessFilter | None = None,
        match_status_filter: FlightMatchStatusFilter | None = None,
        include_keys: Sequence[str] | None = None,
        exclude_keys: Sequence[str] | None = None,
        display_timezone: str = BEIJING,
        sort_by: str | None = None,
        sort_dir: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[CataloguePageRow], int, int]:
        """Fetch paginated flights, counts, issues, and match summaries in one round-trip."""
        order_by = _flight_order_by(sort_by, sort_dir)
        issue_count_sql = (
            "SELECT COUNT(*) FROM public.match_issues issue "
            "WHERE EXISTS (SELECT 1 FROM public.flights f2 "
            "WHERE f2.movement = issue.movement AND f2.flight_id = issue.flight_id "
            "AND f2.start_time IS NOT NULL AND f2.end_time IS NOT NULL)"
        )
        if include_keys is not None and len(include_keys) == 0:
            with self._database.connection() as connection:
                issue_row = connection.execute(issue_count_sql).fetchone()
            return [], 0, int(issue_row[0]) if issue_row is not None else 0

        where_sql, params = _build_filter_where(
            movement=movement,
            query=query,
            route_id=route_id,
            min_points=min_points,
            max_points=max_points,
            stands=stands,
            valid_stands=valid_stands,
            runways=runways,
            start_date=start_date,
            end_date=end_date,
            issues_only=issues_only,
            rejected_route_graph_id=rejected_route_graph_id,
            match_success=match_success,
            match_status_filter=match_status_filter,
            include_keys=include_keys,
            exclude_keys=exclude_keys,
            display_timezone=display_timezone,
        )
        with self._database.connection() as connection:
            counts_row = connection.execute(
                f"""
                SELECT
                    (SELECT COUNT(*) FROM public.flights f WHERE {where_sql}) AS total_count,
                    ({issue_count_sql}) AS issue_count
                """,
                params,
            ).fetchone()
            total = int(counts_row[0]) if counts_row is not None else 0
            issue_count = int(counts_row[1]) if counts_row is not None else 0
            if total == 0 or offset >= total:
                return [], total, issue_count

            rows = connection.execute(
                f"""
                WITH page AS (
                    SELECT
                        f.movement,
                        f.flight_id,
                        f.number,
                        f.number_count,
                        f.start_time,
                        f.end_time,
                        f.point_count,
                        f.effective_point_count,
                        {_EFFECTIVE_STAND_SQL} AS stand,
                        {_EFFECTIVE_STAND_COUNT_SQL} AS effective_stand_count,
                        {_EFFECTIVE_RUNWAY_SQL} AS runway
                    FROM public.flights f
                    WHERE {where_sql}
                    ORDER BY {order_by}
                    LIMIT :limit OFFSET :offset
                ),
                numbered AS (
                    SELECT *, ROW_NUMBER() OVER () AS _ord FROM page
                )
                SELECT
                    fl.movement,
                    fl.flight_id,
                    fl.number,
                    fl.number_count,
                    fl.start_time,
                    fl.end_time,
                    fl.point_count,
                    fl.effective_point_count,
                    fl.stand,
                    fl.effective_stand_count,
                    fl.runway,
                    (mi.flight_id IS NOT NULL) AS is_issue,
                    mi.reason AS issue_reason,
                    mr.graph_id AS mr_graph_id,
                    mr.status AS mr_status,
                    mr.failure_type AS mr_failure_type,
                    mr.error_kind AS mr_error_kind,
                    mr.reason AS mr_reason,
                    mr.elapsed_seconds AS mr_elapsed_seconds,
                    mr.config_json AS mr_config_json,
                    mr.updated_at AS mr_updated_at,
                    (mr.edges_json IS NOT NULL AND mr.edges_json <> '') AS mr_has_edges
                FROM numbered fl
                LEFT JOIN public.match_issues mi
                  ON mi.movement = fl.movement AND mi.flight_id = fl.flight_id
                LEFT JOIN public.flight_match_results mr
                  ON mr.graph_id = :result_graph_id
                 AND mr.movement = fl.movement
                 AND mr.flight_id = fl.flight_id
                ORDER BY fl._ord
                """,
                {**params, "limit": limit, "offset": offset, "result_graph_id": result_graph_id},
            ).fetchall()

        items: list[CataloguePageRow] = []
        for row in rows:
            summary = _row_to_summary(row[0:11])
            flight_key = f"{summary.movement}:{summary.flight_id}"
            is_issue = bool(row[11])
            issue_reason = str(row[12]) if row[12] is not None else None
            mr_status = row[14]
            if mr_status is not None:
                mr_config = dict(row[19]) if isinstance(row[19], dict) else {}
                mr_updated_at = row[20]
                match_public: dict[str, Any] | None = {
                    "flight_key": flight_key,
                    "graph_id": str(row[13]) if row[13] is not None else None,
                    "config": mr_config,
                    "status": str(mr_status),
                    "error": str(row[17]) if row[17] is not None else None,
                    "error_kind": str(row[16]) if row[16] is not None else None,
                    "failure_type": str(row[15]) if row[15] is not None else None,
                    "elapsed_seconds": float(row[18] or 0.0),
                    "task_id": None,
                    "updated_at": mr_updated_at.isoformat() if mr_updated_at is not None else None,
                    "has_path": bool(row[21]) and str(mr_status) == "success",
                }
            else:
                match_public = None
            items.append(
                CataloguePageRow(
                    flight_key=flight_key,
                    summary=summary,
                    is_issue=is_issue,
                    issue_reason=issue_reason,
                    match_public=match_public,
                )
            )
        return items, total, issue_count

    def query_flight_keys(
        self,
        *,
        movement: str | None = None,
        query: str = "",
        route_id: str | None = None,
        min_points: int = 0,
        max_points: int | None = None,
        stands: tuple[str, ...] = (),
        valid_stands: Sequence[str] | None = None,
        runways: tuple[str, ...] = (),
        start_date: date | None = None,
        end_date: date | None = None,
        issues_only: bool = False,
        rejected_route_graph_id: str | None = None,
        match_success: FlightSuccessFilter | None = None,
        match_status_filter: FlightMatchStatusFilter | None = None,
        include_keys: Sequence[str] | None = None,
        exclude_keys: Sequence[str] | None = None,
        display_timezone: str = BEIJING,
    ) -> list[str]:
        """Return ordered deterministic flight_keys matching filters directly from PostgreSQL."""
        if include_keys is not None and len(include_keys) == 0:
            return []
        where_sql, params = _build_filter_where(
            movement=movement,
            query=query,
            route_id=route_id,
            min_points=min_points,
            max_points=max_points,
            stands=stands,
            valid_stands=valid_stands,
            runways=runways,
            start_date=start_date,
            end_date=end_date,
            issues_only=issues_only,
            rejected_route_graph_id=rejected_route_graph_id,
            match_success=match_success,
            match_status_filter=match_status_filter,
            include_keys=include_keys,
            exclude_keys=exclude_keys,
            display_timezone=display_timezone,
        )
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT f.movement, f.flight_id
                FROM public.flights f
                WHERE {where_sql}
                ORDER BY f.movement, f.flight_id
                """,
                params,
            ).fetchall()
        return [f"{row[0]}:{row[1]}" for row in rows]

    def summaries(
        self,
        *,
        movement: str | None = None,
        query: str = "",
        min_points: int = 0,
        max_points: int | None = None,
        stands: tuple[str, ...] = (),
        valid_stands: Sequence[str] | None = None,
        runways: tuple[str, ...] = (),
        start_date: date | None = None,
        end_date: date | None = None,
        display_timezone: str = BEIJING,
    ) -> Iterator[FlightSummary]:
        where_sql, params = _build_filter_where(
            movement=movement,
            query=query,
            min_points=min_points,
            max_points=max_points,
            stands=stands,
            valid_stands=valid_stands,
            runways=runways,
            start_date=start_date,
            end_date=end_date,
            display_timezone=display_timezone,
        )
        with self._database.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT
                    f.movement,
                    f.flight_id,
                    f.number,
                    f.number_count,
                    f.start_time,
                    f.end_time,
                    f.point_count,
                    f.effective_point_count,
                    {_EFFECTIVE_STAND_SQL} AS stand,
                    {_EFFECTIVE_STAND_COUNT_SQL} AS effective_stand_count,
                    {_EFFECTIVE_RUNWAY_SQL} AS runway
                FROM public.flights f
                WHERE {where_sql}
                ORDER BY f.movement, f.flight_id
                """,
                params,
            ).fetchall()

        for row in rows:
            yield _row_to_summary(row)
