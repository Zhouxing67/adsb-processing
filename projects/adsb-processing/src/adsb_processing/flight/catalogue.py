"""Flight catalogue, SQL pagination, and validation-cohort queries (PostgreSQL / SQLAlchemy 2.0)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Date,
    Select,
    Text,
    and_,
    any_,
    case,
    cast,
    exists,
    false,
    func,
    literal,
    literal_column,
    not_,
    or_,
    select,
    table,
)
from sqlalchemy import (
    column as sql_column,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session, aliased

from adsb_processing.db import PostgresConnection
from adsb_processing.db.snapshot import SnapshotCache, snapshot_marker

from .header import header_from_row
from .keys import parse_flight_key, split_flight_keys
from .match_results import FlightMatchSummary
from .models import FlightHeader, FlightSummary
from .tables import (
    FlightMatchResultRow,
    FlightRow,
    MatchIssueRow,
    route_library_status_table,
)

BEIJING = "Asia/Shanghai"


def _normalized_od(column: Any) -> ColumnElement[str | None]:
    # Keep the empty literal constant so prepared plans match the expression indexes.
    return func.nullif(func.btrim(column), literal_column("''"))


def _od_membership(column: ColumnElement[str | None], values: Sequence[str]) -> ColumnElement[bool]:
    matches = column == any_(cast(list(values), ARRAY(Text)))
    return or_(matches, column.is_(None)) if "" in values else matches


def _effective_runway_expr(row: Any = FlightRow) -> ColumnElement[str | None]:
    return _normalized_od(row.runway)


def _effective_flight_number_expr(row: Any = FlightRow) -> ColumnElement[str | None]:
    return func.nullif(func.btrim(row.number), "")


def _effective_stand_expr(row: Any = FlightRow) -> ColumnElement[str | None]:
    return _normalized_od(row.stand)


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
    nullable_columns: dict[str, ColumnElement[Any]] = {
        "flight_number": _effective_flight_number_expr(row),
        "stand": _effective_stand_expr(row),
        "runway": _effective_runway_expr(row),
    }
    column: Any = {
        "point_count": row.point_count,
        "effective_point_count": row.effective_point_count,
        "start_time": row.start_time,
        **nullable_columns,
    }.get(sort_by)
    if column is None:
        raise ValueError(f"Unsupported flight sort_by: {sort_by!r}")
    direction = (sort_dir or "desc").lower()
    if direction not in {"asc", "desc"}:
        raise ValueError(f"Unsupported sort_dir: {sort_dir!r}")
    primary = column.desc() if direction == "desc" else column.asc()
    if sort_by in nullable_columns:
        primary = primary.nullslast()
    return (primary, *default_order)


def _row_to_summary(row: FlightRow) -> FlightSummary:
    runway = row.runway or ""
    assert row.start_time is not None and row.end_time is not None
    return FlightSummary(
        movement=row.movement,
        flight_id=row.flight_id,
        flight_number=row.number,
        start_time=row.start_time.astimezone(timezone.utc),
        end_time=row.end_time.astimezone(timezone.utc),
        point_count=row.point_count,
        stand_position=row.stand,
        runway=runway or None,
        effective_point_count=row.effective_point_count,
    )


RouteLibraryFilterStatus = Literal["unimported", "imported", "not_rejected", "rejected"]
ROUTE_LIBRARY_FILTER_STATUSES: frozenset[str] = frozenset(
    {"unimported", "imported", "not_rejected", "rejected"}
)
DecodedODFilterType = Literal["stand", "runway", "both", "stand_only", "runway_only", "none"]
DECODED_OD_FILTER_TYPES: frozenset[str] = frozenset(
    {"stand", "runway", "both", "stand_only", "runway_only", "none"}
)
SurfaceSampleTierFilter = Literal[
    "priority",
    "estimated",
    "turnaround_check",
    "block_check",
    "missing_duration",
    "shared_track",
]
SURFACE_SAMPLE_TIER_FILTERS: frozenset[str] = frozenset(
    {
        "priority",
        "estimated",
        "turnaround_check",
        "block_check",
        "missing_duration",
        "shared_track",
    }
)
SurfaceTurnaroundFilter = Literal[
    "suspected_tow",
    "mismatch_unconfirmed",
    "same_stand",
    "insufficient",
    "unpaired",
]
SURFACE_TURNAROUND_FILTERS: frozenset[str] = frozenset(
    {"suspected_tow", "mismatch_unconfirmed", "same_stand", "insufficient", "unpaired"}
)


@dataclass(frozen=True, slots=True)
class FlightMatchStatusFilter:
    """SQL-pushed persisted match status / failure_type filter."""

    graph_id: str
    status: str | None = None
    failure_type: str | None = None
    conflict_type: str | None = None
    decoded_od_type: DecodedODFilterType | None = None


@dataclass(frozen=True, slots=True)
class FlightRouteLibraryFilter:
    """SQL-pushed route library association status filter for current-graph matches."""

    graph_id: str
    status: RouteLibraryFilterStatus


@dataclass(frozen=True, slots=True)
class CataloguePageRow:
    flight_key: str
    summary: FlightSummary
    is_issue: bool
    issue_reason: str | None
    match: FlightMatchSummary


def _build_match_status_clause(flt: FlightMatchStatusFilter) -> ColumnElement[bool]:
    query = select(literal(1)).where(
        FlightMatchResultRow.is_standard(),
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
            if flt.conflict_type == "none":
                # Empty conflict lists alone also occur when endpoints could not be assessed.
                query = query.where(
                    diagnostics["phase1_result"].astext.in_(("accepted", "label_conflict")),
                    diagnostics["conflicts"] == [],
                )
            else:
                query = query.where(
                    diagnostics.contains({"phase1_result": "label_conflict"}),
                    diagnostics["conflicts"] != [],
                )
                if flt.conflict_type != "any":
                    fields = (
                        ["stand", "runway"] if flt.conflict_type == "both" else [flt.conflict_type]
                    )
                    query = query.where(diagnostics.contains({"conflicts": fields}))
        if flt.decoded_od_type:
            diagnostics = FlightMatchResultRow.diagnostics
            decoded_stand = func.nullif(func.btrim(diagnostics[("decoded_od", "stand")].astext), "")
            decoded_runway = func.nullif(
                func.btrim(diagnostics[("decoded_od", "runway")].astext), ""
            )
            has_stand = decoded_stand.is_not(None)
            has_runway = decoded_runway.is_not(None)
            no_stand = decoded_stand.is_(None)
            no_runway = decoded_runway.is_(None)
            if flt.decoded_od_type == "stand":
                query = query.where(has_stand)
            elif flt.decoded_od_type == "runway":
                query = query.where(has_runway)
            elif flt.decoded_od_type == "both":
                query = query.where(has_stand, has_runway)
            elif flt.decoded_od_type == "stand_only":
                query = query.where(has_stand, no_runway)
            elif flt.decoded_od_type == "runway_only":
                query = query.where(no_stand, has_runway)
            elif flt.decoded_od_type == "none":
                query = query.where(no_stand, no_runway)
            else:
                raise ValueError(f"Unsupported decoded_od_type: {flt.decoded_od_type!r}")
        persisted = exists(query)

    return persisted


def _build_route_library_clause(flt: FlightRouteLibraryFilter) -> ColumnElement[bool]:
    rl = route_library_status_table.c
    base_match = (
        FlightMatchResultRow.is_standard(),
        FlightMatchResultRow.graph_id == flt.graph_id,
        FlightMatchResultRow.movement == FlightRow.movement,
        FlightMatchResultRow.flight_id == FlightRow.flight_id,
        FlightMatchResultRow.status == "success",
    )
    if flt.status == "unimported":
        return exists(
            select(literal(1))
            .select_from(FlightMatchResultRow)
            .outerjoin(route_library_status_table, rl.route_id == FlightMatchResultRow.route_id)
            .where(*base_match, rl.route_id.is_(None))
        )
    if flt.status == "imported":
        return exists(
            select(literal(1))
            .select_from(FlightMatchResultRow)
            .join(route_library_status_table, rl.route_id == FlightMatchResultRow.route_id)
            .where(*base_match)
        )
    if flt.status == "not_rejected":
        return exists(
            select(literal(1))
            .select_from(FlightMatchResultRow)
            .join(route_library_status_table, rl.route_id == FlightMatchResultRow.route_id)
            .where(*base_match, rl.status != "rejected")
        )
    if flt.status == "rejected":
        return exists(
            select(literal(1))
            .select_from(FlightMatchResultRow)
            .join(route_library_status_table, rl.route_id == FlightMatchResultRow.route_id)
            .where(*base_match, rl.status == "rejected")
        )
    raise ValueError(f"Unsupported route_library_status: {flt.status!r}")


@dataclass(frozen=True, slots=True, kw_only=True)
class FlightQuery:
    movement: str | None = None
    query: str = ""
    route_id: str | None = None
    stem_id: str | None = None
    reference_only: bool = False
    min_points: int = 0
    max_points: int | None = None
    stands: tuple[str, ...] = ()
    valid_stands: tuple[str, ...] | None = None
    runways: tuple[str, ...] = ()
    start_date: date | None = None
    end_date: date | None = None
    issues_only: bool = False
    sample_tier: SurfaceSampleTierFilter | None = None
    turnaround_status: SurfaceTurnaroundFilter | None = None
    released_inference_only: bool = False
    stand_candidate_only: bool = False
    route_graph_id: str | None = None
    od_field: str | None = None
    route_library_filter: FlightRouteLibraryFilter | None = None
    match_status_filter: FlightMatchStatusFilter | None = None
    include_keys: tuple[str, ...] | None = None
    display_timezone: str = BEIJING


def _build_filter_clauses(criteria: FlightQuery) -> list[ColumnElement[bool]]:
    clauses: list[ColumnElement[bool]] = [
        FlightRow.start_time.is_not(None),
        FlightRow.end_time.is_not(None),
        FlightRow.point_count >= criteria.min_points,
    ]
    if criteria.movement:
        clauses.append(FlightRow.movement == criteria.movement)
    if criteria.max_points is not None:
        clauses.append(FlightRow.point_count <= criteria.max_points)

    search = criteria.query.lower()
    if search:
        clauses.append(
            or_(
                func.strpos(func.lower(FlightRow.flight_id), search) > 0,
                and_(
                    FlightRow.number.is_not(None),
                    func.strpos(func.lower(FlightRow.number), search) > 0,
                ),
            )
        )

    if criteria.stands:
        stand = FlightRow.stand.expression
        clauses.append(
            and_(
                ~FlightRow.conflict_fields.has_key("stand"),
                _od_membership(stand, criteria.stands),
            )
        )

    if criteria.valid_stands is not None:
        if criteria.valid_stands:
            clauses.append(
                or_(
                    FlightRow.conflict_fields.has_key("stand"),
                    and_(
                        FlightRow.stand.is_not(None),
                        not_(
                            FlightRow.stand == any_(cast(list(criteria.valid_stands), ARRAY(Text)))
                        ),
                    ),
                )
            )
        else:
            clauses.append(
                or_(FlightRow.conflict_fields.has_key("stand"), FlightRow.stand.is_not(None))
            )

    if criteria.runways:
        clauses.append(
            and_(
                ~FlightRow.conflict_fields.has_key("runway"),
                _od_membership(_effective_runway_expr(), criteria.runways),
            )
        )

    if criteria.start_date is not None:
        start_ts = datetime.combine(
            criteria.start_date, time.min, ZoneInfo(criteria.display_timezone)
        )
        clauses.append(FlightRow.start_time >= start_ts.astimezone(timezone.utc))
    if criteria.end_date is not None:
        end_ts = datetime.combine(
            criteria.end_date + timedelta(days=1), time.min, ZoneInfo(criteria.display_timezone)
        )
        clauses.append(FlightRow.start_time < end_ts.astimezone(timezone.utc))

    if criteria.stem_id:
        # A stem is supported only by admitted samples on the active graph.
        if not criteria.route_graph_id:
            raise ValueError("stem filter requires a graph")
        # Direct-read join over route_decompositions and flight_surface_routes.
        parts = table(
            "route_decompositions",
            sql_column("graph_id"),
            sql_column("route_id"),
            sql_column("stem_id"),
        )
        quality = table(
            "flight_surface_routes",
            sql_column("graph_id"),
            sql_column("physical_route_id"),
            sql_column("flight_pk"),
            sql_column("admitted"),
        )
        # Resolve a small set of route IDs first so PostgreSQL can use
        # idx_surface_routes_admitted instead of merging every admitted sample.
        routes = select(func.array_agg(parts.c.route_id)).where(
            parts.c.graph_id == criteria.route_graph_id,
            parts.c.stem_id == criteria.stem_id,
        )
        samples = select(func.array_agg(quality.c.flight_pk)).where(
            quality.c.graph_id == criteria.route_graph_id,
            quality.c.admitted.is_(True),
            quality.c.physical_route_id == any_(cast(routes.scalar_subquery(), ARRAY(Text))),
        )
        keys = cast(samples.scalar_subquery(), ARRAY(BigInteger))
        clauses.append(FlightRow.flight_pk == any_(keys))

    if criteria.route_id:
        route_match = select(literal(1)).where(
            FlightMatchResultRow.is_standard(),
            FlightMatchResultRow.route_id == criteria.route_id,
            FlightMatchResultRow.movement == FlightRow.movement,
            FlightMatchResultRow.flight_id == FlightRow.flight_id,
        )
        if criteria.route_graph_id is not None:
            route_match = route_match.where(
                FlightMatchResultRow.graph_id == criteria.route_graph_id
            )
        if criteria.reference_only:
            q = table(
                "flight_surface_routes",
                sql_column("graph_id"),
                sql_column("flight_pk"),
                sql_column("physical_route_id"),
                sql_column("admitted"),
            )
            eligible = select(q.c.flight_pk).where(
                q.c.physical_route_id == criteria.route_id, q.c.admitted.is_(True)
            )
            if criteria.route_graph_id is not None:
                eligible = eligible.where(q.c.graph_id == criteria.route_graph_id)
            clauses.append(FlightRow.flight_pk.in_(eligible))
        clauses.append(exists(route_match))

    if criteria.od_field:
        column = (
            _effective_stand_expr() if criteria.od_field == "stand" else _effective_runway_expr()
        )
        clauses.append(column.is_(None))

    if criteria.issues_only:
        clauses.append(
            exists(
                select(literal(1)).where(
                    MatchIssueRow.movement == FlightRow.movement,
                    MatchIssueRow.flight_id == FlightRow.flight_id,
                )
            )
        )

    if (
        criteria.sample_tier
        or criteria.turnaround_status
        or criteria.released_inference_only
        or criteria.stand_candidate_only
    ):
        if not criteria.route_graph_id:
            raise ValueError("surface filter requires a graph")
        graph_id = criteria.route_graph_id
        flight_airport = case(
            (FlightRow.movement == "arrival", FlightRow.dst_name),
            else_=FlightRow.org_name,
        )
        profiles = table(
            "flight_surface_profiles",
            sql_column("flight_pk"),
            sql_column("airport"),
            sql_column("movement"),
            sql_column("screening_graph_id"),
            sql_column("screening_updated_at"),
            sql_column("track_role"),
            sql_column("unpaired_reason"),
            sql_column("stand_candidate"),
            sql_column("timing_graph_id"),
            sql_column("timing_updated_at"),
            sql_column("sample_tier"),
        )
        if criteria.sample_tier:
            clauses.append(
                exists(
                    select(literal(1)).where(
                        profiles.c.flight_pk == FlightRow.flight_pk,
                        profiles.c.timing_graph_id == graph_id,
                        profiles.c.movement == FlightRow.movement,
                        profiles.c.timing_updated_at == FlightRow.updated_at,
                        profiles.c.airport == flight_airport,
                        profiles.c.sample_tier == criteria.sample_tier,
                    )
                )
            )
        if criteria.stand_candidate_only:
            clauses.append(
                exists(
                    select(literal(1)).where(
                        profiles.c.flight_pk == FlightRow.flight_pk,
                        profiles.c.screening_graph_id == graph_id,
                        profiles.c.screening_updated_at == FlightRow.updated_at,
                        profiles.c.airport == flight_airport,
                        profiles.c.stand_candidate.is_not(None),
                    )
                )
            )
        if criteria.turnaround_status == "unpaired":
            clauses.append(
                exists(
                    select(literal(1)).where(
                        profiles.c.flight_pk == FlightRow.flight_pk,
                        profiles.c.screening_graph_id == graph_id,
                        profiles.c.screening_updated_at == FlightRow.updated_at,
                        profiles.c.airport == flight_airport,
                        profiles.c.track_role == "single",
                        profiles.c.unpaired_reason.is_not(None),
                    )
                )
            )
        elif criteria.turnaround_status:
            turnarounds = table(
                "flight_turnarounds",
                sql_column("arrival_flight_pk"),
                sql_column("departure_flight_pk"),
                sql_column("tow_status"),
            )
            peer_profile = profiles.alias("peer_profile")
            peer_flight = FlightRow.__table__.alias("peer_flight")
            peer_airport = case(
                (peer_flight.c.movement == "arrival", peer_flight.c.dst_name),
                else_=peer_flight.c.org_name,
            )
            peer_pk = case(
                (FlightRow.movement == "arrival", turnarounds.c.departure_flight_pk),
                else_=turnarounds.c.arrival_flight_pk,
            )
            clauses.append(
                exists(
                    select(literal(1))
                    .select_from(
                        profiles.join(
                            turnarounds,
                            or_(
                                and_(
                                    FlightRow.movement == "arrival",
                                    turnarounds.c.arrival_flight_pk == FlightRow.flight_pk,
                                ),
                                and_(
                                    FlightRow.movement == "departure",
                                    turnarounds.c.departure_flight_pk == FlightRow.flight_pk,
                                ),
                            ),
                        )
                        .join(
                            peer_profile,
                            and_(
                                peer_profile.c.flight_pk == peer_pk,
                                peer_profile.c.screening_graph_id == profiles.c.screening_graph_id,
                                peer_profile.c.airport == profiles.c.airport,
                            ),
                        )
                        .join(
                            peer_flight,
                            and_(
                                peer_flight.c.flight_pk == peer_profile.c.flight_pk,
                                peer_flight.c.updated_at == peer_profile.c.screening_updated_at,
                                peer_airport == peer_profile.c.airport,
                            ),
                        )
                    )
                    .where(
                        profiles.c.flight_pk == FlightRow.flight_pk,
                        profiles.c.screening_graph_id == graph_id,
                        profiles.c.screening_updated_at == FlightRow.updated_at,
                        profiles.c.airport == flight_airport,
                        turnarounds.c.tow_status == criteria.turnaround_status,
                    )
                )
            )
        if criteria.released_inference_only:
            routes = table(
                "flight_surface_routes",
                sql_column("graph_id"),
                sql_column("flight_pk"),
                sql_column("is_released_candidate"),
            )
            clauses.append(
                exists(
                    select(literal(1)).where(
                        routes.c.graph_id == graph_id,
                        routes.c.flight_pk == FlightRow.flight_pk,
                        routes.c.is_released_candidate.is_(True),
                    )
                )
            )
            clauses.append(
                exists(
                    select(literal(1)).where(
                        FlightMatchResultRow.graph_id == graph_id,
                        FlightMatchResultRow.movement == FlightRow.movement,
                        FlightMatchResultRow.flight_id == FlightRow.flight_id,
                        FlightMatchResultRow.status == "success",
                        FlightMatchResultRow.route_id.is_not(None),
                        FlightMatchResultRow.is_standard(),
                    )
                )
            )

    if criteria.route_library_filter is not None:
        clauses.append(_build_route_library_clause(criteria.route_library_filter))

    if criteria.match_status_filter is not None:
        clauses.append(_build_match_status_clause(criteria.match_status_filter))

    if criteria.include_keys is not None:
        clauses.append(_key_membership_clause(criteria.include_keys))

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
    raw_runway = row["runway"]
    runway = str(raw_runway) if raw_runway is not None else ""
    number = row["number"]
    stand = row["stand"]
    return FlightSummary(
        movement=movement,
        flight_id=str(row["flight_id"]),
        flight_number=str(number) if number is not None else None,
        start_time=row["start_time"].astimezone(timezone.utc),
        end_time=row["end_time"].astimezone(timezone.utc),
        point_count=int(row["point_count"]),
        stand_position=str(stand) if stand is not None else None,
        runway=runway or None,
        effective_point_count=int(row["effective_point_count"]),
    )


def _match_summary(row: Any) -> FlightMatchSummary:
    if row["mr_status"] is None:
        return FlightMatchSummary()
    return FlightMatchSummary(
        graph_id=row["mr_graph_id"], status=row["mr_status"],
        config=row["mr_config_json"] or {}, diagnostics=row["mr_diagnostics"],
        reason=row["mr_reason"], error_kind=row["mr_error_kind"],
        failure_type=row["mr_failure_type"], elapsed_seconds=float(row["mr_elapsed_seconds"] or 0),
        updated_at=row["mr_updated_at"], has_edges=bool(row["mr_has_edges"]),
    )


def _with_catalogue_state(stmt: Select, fl: Any, result_graph_id: str) -> Select:
    return (
        stmt.add_columns(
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
            FlightMatchResultRow.route_id.is_not(None).label("mr_has_edges"),
        )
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
                FlightMatchResultRow.is_standard(),
                FlightMatchResultRow.graph_id == result_graph_id,
                FlightMatchResultRow.movement == fl.movement,
                FlightMatchResultRow.flight_id == fl.flight_id,
            ),
        )
    )


def _catalogue_item(row: Any, summary: FlightSummary) -> CataloguePageRow:
    return CataloguePageRow(
        flight_key=f"{summary.movement}:{summary.flight_id}",
        summary=summary,
        is_issue=bool(row["is_issue"]),
        issue_reason=str(row["issue_reason"]) if row["issue_reason"] is not None else None,
        match=_match_summary(row),
    )


class FlightCatalogueRepository:
    def __init__(self, database: PostgresConnection) -> None:
        self._database = database
        self._options = SnapshotCache[dict[str, list[str]]]()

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
        with self._database.session() as session:
            return self._options.read(
                session.scalar(select(snapshot_marker())), lambda: self._load_options(session)
            )

    @staticmethod
    def _load_options(session: Session) -> dict[str, list[str]]:
        valid_time = (FlightRow.start_time.is_not(None), FlightRow.end_time.is_not(None))
        runway = _effective_runway_expr()
        stands = select(FlightRow.stand).distinct().where(*valid_time, FlightRow.stand.is_not(None))
        runways = select(runway).distinct().where(*valid_time, runway.is_not(None))
        row = session.execute(select(
            func.array(stands.order_by(FlightRow.stand).scalar_subquery()),
            func.array(runways.order_by(runway).scalar_subquery()),
        )).one()
        return {"stand_options": list(row[0]), "runway_options": list(row[1])}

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

    def detail_row(
        self, flight_key: str, result_graph_id: str
    ) -> tuple[CataloguePageRow, FlightHeader] | None:
        identity = parse_flight_key(flight_key)
        if identity is None:
            return None
        stmt = _with_catalogue_state(select(FlightRow), FlightRow, result_graph_id).where(
            FlightRow.movement == identity[0],
            FlightRow.flight_id == identity[1],
            FlightRow.start_time.is_not(None),
            FlightRow.end_time.is_not(None),
            FlightRow.point_count >= 0,
        )
        with self._database.session() as session:
            row = session.execute(stmt).mappings().one_or_none()
            if row is None:
                return None
            flight = row[FlightRow]
            return _catalogue_item(row, _row_to_summary(flight)), header_from_row(flight)

    def query_catalogue_page(
        self,
        criteria: FlightQuery = FlightQuery(),
        *,
        result_graph_id: str,
        sort_by: str | None = None,
        sort_dir: str | None = None,
        offset: int = 0,
        limit: int = 20,
        options_out: dict[str, list[str]] | None = None,
    ) -> tuple[list[CataloguePageRow], int, int]:
        """Read page and counts, optionally sharing their snapshot with catalogue options."""
        order_by = _flight_order_by(sort_by, sort_dir)
        with self._database.session() as session:
            clauses = _build_filter_clauses(criteria)
            counts_row = session.execute(
                select(
                    select(func.count())
                    .select_from(FlightRow)
                    .where(*clauses)
                    .scalar_subquery()
                    .label("total_count"),
                    _issue_count_stmt().scalar_subquery().label("issue_count"),
                    snapshot_marker().label("snapshot"),
                )
            ).one()
            if options_out is not None:
                options_out.update(
                    self._options.read(counts_row.snapshot, lambda: self._load_options(session))
                )
            total = int(counts_row.total_count or 0)
            issue_count = int(counts_row.issue_count or 0)
            if total == 0 or offset >= total:
                return [], total, issue_count

            page_cte = (
                select(
                    FlightRow.movement,
                    FlightRow.flight_id,
                    FlightRow.number,
                    FlightRow.start_time,
                    FlightRow.end_time,
                    FlightRow.point_count,
                    FlightRow.effective_point_count,
                    FlightRow.stand,
                    FlightRow.runway,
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
                    _with_catalogue_state(
                        select(page_cte),
                        fl,
                        result_graph_id,
                    ).order_by(*page_order)
                )
                .mappings()
                .all()
            )

        items = [_catalogue_item(row, _mapping_to_summary(row)) for row in page_rows]
        return items, total, issue_count

    def query_flight_keys(
        self,
        criteria: FlightQuery = FlightQuery(),
    ) -> list[str]:
        """Return ordered flight_keys matching filters."""
        if criteria.include_keys == ():
            return []
        clauses = _build_filter_clauses(criteria)
        with self._database.session() as session:
            rows = session.execute(
                select(FlightRow.movement, FlightRow.flight_id)
                .where(*clauses)
                .order_by(FlightRow.movement, FlightRow.flight_id)
            ).all()
        return [f"{movement_val}:{flight_id_val}" for movement_val, flight_id_val in rows]
