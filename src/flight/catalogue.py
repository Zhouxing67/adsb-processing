"""Flight catalogue, SQL pagination, and validation-cohort queries (PostgreSQL / SQLAlchemy 2.0)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import (
    ColumnElement,
    Date,
    Text,
    and_,
    any_,
    case,
    cast,
    exists,
    false,
    func,
    literal,
    not_,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import aliased

from db import PostgresConnection

from .keys import split_flight_keys
from .models import FlightSummary
from .od_review import candidates as od_candidates
from .tables import (
    FlightMatchResultRow,
    FlightRow,
    MatchIssueRow,
    route_library_status_table,
)

BEIJING = "Asia/Shanghai"

STAND_COLUMNS = {
    "departure": ("flights", "dep_stand_position"),
    "arrival": ("flights", "arr_stand_position"),
}

def _effective_runway_expr() -> ColumnElement[str | None]:
    return func.nullif(
        func.btrim(
            case(
                (FlightRow.movement == "departure", FlightRow.org_runway),
                (FlightRow.movement == "arrival", FlightRow.dst_runway),
                else_=None,
            )
        ),
        "",
    )


def _key_membership_clause(
    keys: Sequence[str],
    movement_col: Any = FlightRow.movement,
    flight_id_col: Any = FlightRow.flight_id,
) -> ColumnElement[bool]:
    movements, flight_ids = split_flight_keys(keys)
    if not movements:
        return false()
    unnest = func.unnest(
        cast(movements, ARRAY(Text)),
        cast(flight_ids, ARRAY(Text)),
    ).table_valued("_m", "_id").render_derived()
    return exists(
        select(literal(1))
        .select_from(unnest)
        .where(unnest.c._m == movement_col, unnest.c._id == flight_id_col)
    )


def _flight_order_by(
    sort_by: str | None, sort_dir: str | None, row: type[FlightRow] = FlightRow
) -> tuple[Any, ...]:
    default_order = (row.movement, row.flight_id)
    if sort_by is None:
        return default_order
    column = {
        "point_count": row.point_count,
        "effective_point_count": row.effective_point_count,
        "start_time": row.start_time,
    }.get(sort_by)
    if column is None:
        raise ValueError(f"Unsupported flight sort_by: {sort_by!r}")
    direction = (sort_dir or "desc").lower()
    if direction not in {"asc", "desc"}:
        raise ValueError(f"Unsupported sort_dir: {sort_dir!r}")
    primary = column.desc() if direction == "desc" else column.asc()
    return (primary, *default_order)


def _row_to_summary(row: FlightRow) -> FlightSummary:
    raw_runway = (
        row.org_runway
        if row.movement == "departure"
        else row.dst_runway
        if row.movement == "arrival"
        else None
    )
    runway = raw_runway or ""
    assert row.start_time is not None and row.end_time is not None
    return FlightSummary(
        movement=row.movement,
        flight_id=row.flight_id,
        flight_number=row.number if row.number_count == 1 and row.number is not None else None,
        number_count=row.number_count,
        start_time=row.start_time.astimezone(timezone.utc),
        end_time=row.end_time.astimezone(timezone.utc),
        point_count=row.point_count,
        stand_position=row.stand if row.stand_count <= 1 and row.stand is not None else None,
        stand_count=row.stand_count,
        runway=runway or None,
        effective_point_count=row.effective_point_count,
    )


@dataclass(frozen=True, slots=True)
class FlightMatchStatusFilter:
    """SQL-pushed persisted match status / failure_type filter."""

    graph_id: str
    status: str | None = None
    failure_type: str | None = None
    conflict_type: str | None = None


@dataclass(frozen=True, slots=True)
class CataloguePageRow:
    flight_key: str
    summary: FlightSummary
    is_issue: bool
    issue_reason: str | None
    match_public: dict[str, Any] | None


def _build_match_status_clause(flt: FlightMatchStatusFilter) -> ColumnElement[bool]:
    query = select(literal(1)).where(
        FlightMatchResultRow.graph_id == flt.graph_id,
        FlightMatchResultRow.movement == FlightRow.movement,
        FlightMatchResultRow.flight_id == FlightRow.flight_id,
    )
    if flt.status == "unmatched":
        persisted = ~exists(query)
    else:
        if flt.status:
            query = query.where(FlightMatchResultRow.status == flt.status)
        if flt.failure_type:
            query = query.where(FlightMatchResultRow.failure_type == flt.failure_type)
        if flt.conflict_type:
            diagnostics = FlightMatchResultRow.diagnostics
            query = query.where(diagnostics.contains({"phase1_result": "label_conflict"}))
            if flt.conflict_type != "any":
                fields = ["stand", "runway"] if flt.conflict_type == "both" else [flt.conflict_type]
                query = query.where(diagnostics.contains({"conflicts": fields}))
        persisted = exists(query)

    return persisted


def _build_filter_clauses(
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
    od_graph: str | None = None,
    od_field: str | None = None,
    od_state: str | None = None,
    rejected_route_graph_id: str | None = None,
    match_status_filter: FlightMatchStatusFilter | None = None,
    include_keys: Sequence[str] | None = None,
    display_timezone: str = BEIJING,
) -> list[ColumnElement[bool]]:
    clauses: list[ColumnElement[bool]] = [
        FlightRow.start_time.is_not(None),
        FlightRow.end_time.is_not(None),
        FlightRow.point_count >= min_points,
    ]
    if movement:
        clauses.append(FlightRow.movement == movement)
    if max_points is not None:
        clauses.append(FlightRow.point_count <= max_points)

    search = query.lower()
    if search:
        clauses.append(
            or_(
                func.strpos(func.lower(FlightRow.flight_id), search) > 0,
                and_(
                    FlightRow.number_count == 1,
                    FlightRow.number.is_not(None),
                    func.strpos(func.lower(FlightRow.number), search) > 0,
                ),
            )
        )

    def effective_value(field: str, original: ColumnElement) -> ColumnElement:
        if not od_graph:
            return original
        c = od_candidates.c
        accepted = (
            select(c.value)
            .where(
                c.flight_pk == FlightRow.flight_pk,
                c.graph_id == od_graph,
                c.field == field,
                c.state == "accepted",
            )
            .scalar_subquery()
        )
        return func.coalesce(original, accepted)

    if stands:
        stand = effective_value("stand", FlightRow.stand.expression)
        clauses.append(
            and_(
                FlightRow.stand_count <= 1,
                func.coalesce(stand, "") == any_(cast(list(stands), ARRAY(Text))),
            )
        )

    if valid_stands is not None:
        if valid_stands:
            clauses.append(
                or_(
                    FlightRow.stand_count > 1,
                    and_(
                        FlightRow.stand.is_not(None),
                        not_(FlightRow.stand == any_(cast(list(valid_stands), ARRAY(Text)))),
                    ),
                )
            )
        else:
            clauses.append(or_(FlightRow.stand_count > 1, FlightRow.stand.is_not(None)))

    if runways:
        clauses.append(
            func.coalesce(effective_value("runway", _effective_runway_expr()), "")
            == any_(cast(list(runways), ARRAY(Text)))
        )

    if start_date is not None:
        start_ts = datetime.combine(start_date, time.min, ZoneInfo(display_timezone))
        clauses.append(FlightRow.start_time >= start_ts.astimezone(timezone.utc))
    if end_date is not None:
        end_ts = datetime.combine(
            end_date + timedelta(days=1), time.min, ZoneInfo(display_timezone)
        )
        clauses.append(FlightRow.start_time < end_ts.astimezone(timezone.utc))

    if route_id:
        clauses.append(
            exists(
                select(literal(1)).where(
                    FlightMatchResultRow.route_id == route_id,
                    FlightMatchResultRow.movement == FlightRow.movement,
                    FlightMatchResultRow.flight_id == FlightRow.flight_id,
                )
            )
        )

    if od_field or od_state:
        c = od_candidates.c
        candidate = select(literal(1)).select_from(od_candidates).where(
            c.graph_id == od_graph, c.flight_pk == FlightRow.flight_pk,
        )
        runway = case((FlightRow.movement == "departure", FlightRow.org_runway),
                      else_=FlightRow.dst_runway)
        missing_stand = func.nullif(func.trim(FlightRow.stand), "").is_(None)
        missing_runway = func.nullif(func.trim(runway), "").is_(None)
        if od_field:
            candidate = candidate.where(c.field == od_field)
            clauses.append(missing_stand if od_field == "stand" else missing_runway)
        if od_state == "unavailable":
            if od_field:
                clauses.append(~exists(candidate))
            else:
                clauses.append(or_(
                    and_(missing_stand, ~exists(candidate.where(c.field == "stand"))),
                    and_(missing_runway, ~exists(candidate.where(c.field == "runway"))),
                ))
        elif od_state:
            clauses.append(exists(candidate.where(c.state == od_state)))

    if issues_only:
        clauses.append(
            exists(
                select(literal(1)).where(
                    MatchIssueRow.movement == FlightRow.movement,
                    MatchIssueRow.flight_id == FlightRow.flight_id,
                )
            )
        )

    if rejected_route_graph_id is not None:
        rl = route_library_status_table.c
        clauses.append(
            exists(
                select(literal(1))
                .select_from(FlightMatchResultRow)
                .join(route_library_status_table, rl.route_id == FlightMatchResultRow.route_id)
                .where(
                    FlightMatchResultRow.graph_id == rejected_route_graph_id,
                    FlightMatchResultRow.movement == FlightRow.movement,
                    FlightMatchResultRow.flight_id == FlightRow.flight_id,
                    rl.status == "rejected",
                )
            )
        )

    if match_status_filter is not None:
        clauses.append(_build_match_status_clause(match_status_filter))

    if include_keys is not None:
        clauses.append(_key_membership_clause(include_keys))

    return clauses


def _issue_count_stmt() -> Any:
    return select(func.count()).select_from(MatchIssueRow).where(
        exists(
            select(literal(1)).where(
                FlightRow.movement == MatchIssueRow.movement,
                FlightRow.flight_id == MatchIssueRow.flight_id,
                FlightRow.start_time.is_not(None),
                FlightRow.end_time.is_not(None),
            )
        )
    )


def _mapping_to_summary(row: Any) -> FlightSummary:
    movement = str(row["movement"])
    raw_runway = (
        row["org_runway"]
        if movement == "departure"
        else row["dst_runway"]
        if movement == "arrival"
        else None
    )
    runway = str(raw_runway) if raw_runway is not None else ""
    number = row["number"]
    number_count = int(row["number_count"])
    stand = row["stand"]
    stand_count = int(row["stand_count"])
    return FlightSummary(
        movement=movement,
        flight_id=str(row["flight_id"]),
        flight_number=str(number) if number_count == 1 and number is not None else None,
        number_count=number_count,
        start_time=row["start_time"].astimezone(timezone.utc),
        end_time=row["end_time"].astimezone(timezone.utc),
        point_count=int(row["point_count"]),
        stand_position=str(stand) if stand_count <= 1 and stand is not None else None,
        stand_count=stand_count,
        runway=runway or None,
        effective_point_count=int(row["effective_point_count"]),
    )


def _mapping_to_match_public(flight_key: str, row: Any) -> dict[str, Any] | None:
    mr_status = row["mr_status"]
    if mr_status is None:
        return None
    raw_config = row["mr_config_json"]
    mr_updated_at = row["mr_updated_at"]
    return {
        "flight_key": flight_key,
        "graph_id": str(row["mr_graph_id"]) if row["mr_graph_id"] is not None else None,
        "config": dict(raw_config) if isinstance(raw_config, dict) else {},
        "status": str(mr_status),
        "diagnostics": row["mr_diagnostics"],
        "error": str(row["mr_reason"]) if row["mr_reason"] is not None else None,
        "error_kind": str(row["mr_error_kind"]) if row["mr_error_kind"] is not None else None,
        "failure_type": (
            str(row["mr_failure_type"]) if row["mr_failure_type"] is not None else None
        ),
        "elapsed_seconds": float(row["mr_elapsed_seconds"] or 0.0),
        "task_id": None,
        "updated_at": mr_updated_at.isoformat() if mr_updated_at is not None else None,
        "has_path": bool(row["mr_has_edges"]) and str(mr_status) == "success",
    }


class FlightCatalogueRepository:
    def __init__(self, database: PostgresConnection) -> None:
        self._database = database

    def dataset_stats(self, *, display_timezone: str = BEIJING) -> dict[str, Any]:
        """Compute dataset bounds in PostgreSQL."""
        local_date = cast(func.timezone(display_timezone, FlightRow.start_time), Date)
        valid_time = (FlightRow.start_time.is_not(None), FlightRow.end_time.is_not(None))
        with self._database.session() as session:
            stats_row = session.execute(
                select(
                    func.count().label("total_flights"),
                    func.coalesce(func.max(FlightRow.point_count), 0).label("max_points"),
                    func.min(local_date).label("min_date"),
                    func.max(local_date).label("max_date"),
                )
                .select_from(FlightRow)
                .where(*valid_time)
            ).one()

        return {
            "total_flights": int(stats_row.total_flights or 0),
            "dataset_max_points": int(stats_row.max_points or 0),
            "dataset_min_date": (
                stats_row.min_date.isoformat() if stats_row.min_date is not None else None
            ),
            "dataset_max_date": (
                stats_row.max_date.isoformat() if stats_row.max_date is not None else None
            ),
        }

    def filter_options(self) -> dict[str, list[str]]:
        """Read current stand and runway options directly from PostgreSQL."""
        valid_time = (FlightRow.start_time.is_not(None), FlightRow.end_time.is_not(None))
        runway = _effective_runway_expr().label("runway")
        with self._database.session() as session:
            stands = session.scalars(
                select(FlightRow.stand).distinct()
                .where(*valid_time, FlightRow.stand_count <= 1, FlightRow.stand.is_not(None))
                .order_by(FlightRow.stand)
            ).all()
            runways = session.scalars(
                select(runway).distinct()
                .where(*valid_time, _effective_runway_expr().is_not(None))
                .order_by(runway)
            ).all()
        return {
            "stand_options": [str(value) for value in stands],
            "runway_options": [str(value) for value in runways],
        }

    def get_by_keys(self, flight_keys: Sequence[str]) -> dict[str, FlightSummary]:
        """Resolve flight summaries by flight_key via UNIQUE (movement, flight_id)."""
        movements, flight_ids = split_flight_keys(flight_keys)
        if not movements:
            return {}
        unnest = (
            func.unnest(
                cast(movements, ARRAY(Text)),
                cast(flight_ids, ARRAY(Text)),
            )
            .table_valued("_m", "_id")
            .render_derived()
        )
        with self._database.session() as session:
            rows = session.scalars(
                select(FlightRow)
                .join(
                    unnest,
                    and_(FlightRow.movement == unnest.c._m, FlightRow.flight_id == unnest.c._id),
                )
                .where(FlightRow.start_time.is_not(None), FlightRow.end_time.is_not(None))
            ).all()
        return {f"{row.movement}:{row.flight_id}": _row_to_summary(row) for row in rows}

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
        od_graph: str | None = None,
        od_field: str | None = None,
        od_state: str | None = None,
        rejected_route_graph_id: str | None = None,
        match_status_filter: FlightMatchStatusFilter | None = None,
        include_keys: Sequence[str] | None = None,
        display_timezone: str = BEIJING,
        sort_by: str | None = None,
        sort_dir: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[CataloguePageRow], int, int]:
        """Fetch paginated flights, counts, issues, and match summaries in 2 SQL statements."""
        order_by = _flight_order_by(sort_by, sort_dir)
        with self._database.session() as session:
            if include_keys is not None and len(include_keys) == 0:
                issue_count = int(session.scalar(_issue_count_stmt()) or 0)
                return [], 0, issue_count

            clauses = _build_filter_clauses(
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
                od_graph=od_graph, od_field=od_field, od_state=od_state,
                rejected_route_graph_id=rejected_route_graph_id,
                match_status_filter=match_status_filter,
                include_keys=include_keys,
                display_timezone=display_timezone,
            )
            counts_row = session.execute(
                select(
                    select(func.count())
                    .select_from(FlightRow)
                    .where(*clauses)
                    .scalar_subquery()
                    .label("total_count"),
                    _issue_count_stmt().scalar_subquery().label("issue_count"),
                )
            ).one()
            total = int(counts_row.total_count or 0)
            issue_count = int(counts_row.issue_count or 0)
            if total == 0 or offset >= total:
                return [], total, issue_count

            page_cte = (
                select(
                    FlightRow.movement,
                    FlightRow.flight_id,
                    FlightRow.number,
                    FlightRow.number_count,
                    FlightRow.start_time,
                    FlightRow.end_time,
                    FlightRow.point_count,
                    FlightRow.effective_point_count,
                    FlightRow.stand,
                    FlightRow.stand_count,
                    FlightRow.org_runway,
                    FlightRow.dst_runway,
                )
                .where(*clauses)
                .order_by(*order_by)
                .limit(limit)
                .offset(offset)
                .cte("page")
            )
            fl = page_cte.c
            page_order = _flight_order_by(sort_by, sort_dir, aliased(FlightRow, page_cte))
            page_rows = (
                session.execute(
                    select(
                        fl.movement,
                        fl.flight_id,
                        fl.number,
                        fl.number_count,
                        fl.start_time,
                        fl.end_time,
                        fl.point_count,
                        fl.effective_point_count,
                        fl.stand,
                        fl.stand_count,
                        fl.org_runway,
                        fl.dst_runway,
                        MatchIssueRow.flight_id.is_not(None).label("is_issue"),
                        MatchIssueRow.reason.label("issue_reason"),
                        FlightMatchResultRow.graph_id.label("mr_graph_id"),
                        FlightMatchResultRow.status.label("mr_status"),
                        FlightMatchResultRow.diagnostics.label("mr_diagnostics"),
                        FlightMatchResultRow.failure_type.label("mr_failure_type"),
                        FlightMatchResultRow.error_kind.label("mr_error_kind"),
                        FlightMatchResultRow.reason.label("mr_reason"),
                        FlightMatchResultRow.elapsed_seconds.label("mr_elapsed_seconds"),
                        FlightMatchResultRow.config_json.label("mr_config_json"),
                        FlightMatchResultRow.updated_at.label("mr_updated_at"),
                        and_(
                            FlightMatchResultRow.edges_json.is_not(None),
                            FlightMatchResultRow.edges_json != "",
                        ).label("mr_has_edges"),
                    )
                    .select_from(page_cte)
                    .outerjoin(
                        MatchIssueRow,
                        and_(
                            MatchIssueRow.movement == fl.movement,
                            MatchIssueRow.flight_id == fl.flight_id,
                        ),
                    )
                    .outerjoin(
                        FlightMatchResultRow,
                        and_(
                            FlightMatchResultRow.graph_id == result_graph_id,
                            FlightMatchResultRow.movement == fl.movement,
                            FlightMatchResultRow.flight_id == fl.flight_id,
                        ),
                    )
                    .order_by(*page_order)
                )
                .mappings()
                .all()
            )

        items: list[CataloguePageRow] = []
        for row in page_rows:
            summary = _mapping_to_summary(row)
            flight_key = f"{summary.movement}:{summary.flight_id}"
            items.append(
                CataloguePageRow(
                    flight_key=flight_key,
                    summary=summary,
                    is_issue=bool(row["is_issue"]),
                    issue_reason=(
                        str(row["issue_reason"]) if row["issue_reason"] is not None else None
                    ),
                    match_public=_mapping_to_match_public(flight_key, row),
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
        od_graph: str | None = None,
        od_field: str | None = None,
        od_state: str | None = None,
        rejected_route_graph_id: str | None = None,
        match_status_filter: FlightMatchStatusFilter | None = None,
        include_keys: Sequence[str] | None = None,
        display_timezone: str = BEIJING,
    ) -> list[str]:
        """Return ordered flight_keys matching filters."""
        if include_keys is not None and len(include_keys) == 0:
            return []
        clauses = _build_filter_clauses(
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
            od_graph=od_graph, od_field=od_field, od_state=od_state,
            rejected_route_graph_id=rejected_route_graph_id,
            match_status_filter=match_status_filter,
            include_keys=include_keys,
            display_timezone=display_timezone,
        )
        with self._database.session() as session:
            rows = session.execute(
                select(FlightRow.movement, FlightRow.flight_id)
                .where(*clauses)
                .order_by(FlightRow.movement, FlightRow.flight_id)
            ).all()
        return [f"{movement_val}:{flight_id_val}" for movement_val, flight_id_val in rows]
