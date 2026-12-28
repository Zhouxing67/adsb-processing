"""Reference admission inputs and flight-level diagnostics, scoped to one graph."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from itertools import batched
from typing import Any, Literal

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class MatchInput:
    movement: Literal["arrival", "departure"]
    flight_id: str
    flight_pk: int
    source_revision: str
    source_month: str
    status: str
    route_id: str | None
    stage: str
    stand_ref: str | None
    runway_ref: str | None
    conflict: bool | None
    route_status: str | None
    anomaly_status: str | None
    same_path: bool | None
    coverage_ratio: float | None
    max_gap_m: float | None
    track_role: str | None
    tow_status: str | None
    sample_tier: str | None
    fresh: bool | None
    boundary: datetime | None
    block_time: datetime | None
    wheel: datetime | None
    block_source_tier: str | None
    edge_source: str | None
    edge_method: str | None
    block_method: str | None
    fast_deleted: bool | None
    event_time: datetime | None = None
    number: str = ""
    start_time: datetime | None = None
    end_time: datetime | None = None
    timing_flags: list[str] | None = None
    time_axis: str | None = None
    matched_length: float | None = None
    matched_stand: str | None = None
    matched_runway: str | None = None
    unbound_edges: str | None = None
    exact_route_ids: list[str] | None = None


_MATCH_INPUT_SQL = """
SELECT
    m.movement,
    m.flight_id,
    f.flight_pk,
    coalesce(f.source_month, 'unknown') AS source_month,
    m.status,
    m.route_id,
    coalesce(m.diagnostics->>'stage', 'unknown') AS stage,
    nullif(upper(trim(f.stand)), '') AS stand_ref,
    nullif(upper(trim(f.runway)), '') AS runway_ref,
    (f.conflict_fields ?| array['stand', 'runway']
        OR m.diagnostics->>'phase1_result' = 'label_conflict'
        OR coalesce(m.diagnostics->'conflicts', '[]'::jsonb) <> '[]'::jsonb) AS conflict,
    r.status AS route_status,
    r.anomaly_status,
    (m.edges_json = r.edges_json AND m.stand_ref = r.stand_ref
        AND m.runway_ref = r.runway_ref AND m.movement = r.movement) AS same_path,
    m.coverage_ratio,
    m.max_gap_m,
    p.track_role,
    coalesce(pa.tow_status, pd.tow_status) AS tow_status,
    p.sample_tier,
    (p.screening_graph_id = m.graph_id AND p.timing_graph_id = m.graph_id
        AND p.movement = f.movement
        AND p.screening_updated_at = f.updated_at AND p.timing_updated_at = f.updated_at
        AND p.airport = CASE WHEN f.movement = 'arrival'
            THEN f.dst_name ELSE f.org_name END) AS fresh,
    CASE WHEN m.movement = 'arrival' THEN p.runway_exit ELSE p.runway_entry END AS boundary,
    CASE WHEN m.movement = 'arrival' THEN p.aibt ELSE p.aobt END AS block_time,
    CASE WHEN m.movement = 'arrival' THEN p.aldt ELSE p.atot END AS wheel,
    p.block_source_tier,
    coalesce(p.timing_evidence->'runway_exit', p.timing_evidence->'runway_entry')
        ->>'source' AS edge_source,
    coalesce(p.timing_evidence->'runway_exit', p.timing_evidence->'runway_entry')
        ->>'method' AS edge_method,
    coalesce(p.timing_evidence->'aibt', p.timing_evidence->'aobt')
        ->>'method' AS block_method,
    (p.timing_evidence->>'includes_deleted_fast' = 'true') AS fast_deleted,
    CASE WHEN f.movement = 'arrival' THEN f.actual_arr ELSE f.actual_dep END AS event_time,
    coalesce(f.number, '') AS number,
    f.start_time,
    f.end_time,
    p.timing_evidence->'reasons' AS timing_flags,
    p.timing_evidence->>'runway' AS time_axis,
    m.total_length_m AS matched_length,
    m.stand_ref AS matched_stand,
    m.runway_ref AS matched_runway,
    CASE WHEN m.route_id IS NULL AND m.status = 'success'
        THEN m.edges_json END AS unbound_edges,
    exact.ids AS exact_route_ids
FROM public.flight_match_results m
JOIN public.flights f USING (movement, flight_id)
LEFT JOIN public.route_library r ON r.route_id = m.route_id AND r.graph_id = m.graph_id
LEFT JOIN LATERAL (
    SELECT array_agg(l.route_id ORDER BY l.route_id) AS ids
    FROM public.route_library l
    WHERE m.route_id IS NULL AND m.status = 'success'
      AND (CASE WHEN f.movement = 'arrival' THEN f.dst_name ELSE f.org_name END) = '北京首都'
      AND l.graph_id = m.graph_id AND l.movement = m.movement
      AND l.stand_ref = m.stand_ref AND l.runway_ref = m.runway_ref
      AND l.edges_json::jsonb = m.edges_json::jsonb
) exact ON true
LEFT JOIN public.flight_surface_profiles p ON p.flight_pk = f.flight_pk
LEFT JOIN public.flight_turnarounds pa
    ON m.movement = 'arrival' AND pa.arrival_flight_pk = f.flight_pk
LEFT JOIN public.flight_turnarounds pd
    ON m.movement = 'departure' AND pd.departure_flight_pk = f.flight_pk
WHERE m.graph_id = :graph
  AND CASE WHEN f.movement = 'arrival' THEN f.dst_name ELSE f.org_name END = :airport
"""


def _row_to_match_input(row: Any) -> MatchInput:
    return MatchInput(
        movement=row["movement"],
        flight_id=row["flight_id"],
        flight_pk=row["flight_pk"],
        source_revision="",
        source_month=row["source_month"],
        status=row["status"],
        route_id=row["route_id"],
        stage=row["stage"],
        stand_ref=row["stand_ref"],
        runway_ref=row["runway_ref"],
        conflict=row["conflict"],
        route_status=row["route_status"],
        anomaly_status=row["anomaly_status"],
        same_path=row["same_path"],
        coverage_ratio=row["coverage_ratio"],
        max_gap_m=row["max_gap_m"],
        track_role=row["track_role"],
        tow_status=row["tow_status"],
        sample_tier=row["sample_tier"],
        fresh=row["fresh"],
        boundary=row["boundary"],
        block_time=row["block_time"],
        wheel=row["wheel"],
        block_source_tier=row["block_source_tier"],
        edge_source=row["edge_source"],
        edge_method=row["edge_method"],
        block_method=row["block_method"],
        fast_deleted=row["fast_deleted"],
        event_time=row["event_time"],
        number=row["number"],
        start_time=row["start_time"],
        end_time=row["end_time"],
        timing_flags=row["timing_flags"],
        time_axis=row["time_axis"],
        matched_length=row["matched_length"],
        matched_stand=row["matched_stand"],
        matched_runway=row["matched_runway"],
        unbound_edges=row["unbound_edges"],
        exact_route_ids=row["exact_route_ids"],
    )


def inputs(session: Session, graph: str, airport: str) -> Iterator[MatchInput]:
    sql = text(_MATCH_INPUT_SQL).execution_options(yield_per=4096)
    for row in session.execute(sql, dict(graph=graph, airport=airport)).mappings():
        yield _row_to_match_input(row)


def record(
    m: MatchInput, graph: str, reasons: list[str], metrics: dict[str, Any]
) -> dict[str, Any]:
    return dict(
        graph=graph,
        pk=m.flight_pk,
        flight=m.flight_id,
        movement=m.movement,
        month=m.source_month,
        stage=m.stage,
        route=m.route_id,
        admitted=not reasons,
        reasons=reasons,
        metrics=metrics,
    )


def store_quality(session: Session, records: Iterable[dict[str, Any]]) -> None:
    sql = text("""
        INSERT INTO public.flight_surface_routes
        (graph_id,movement,flight_id,flight_pk,source_month,stage,physical_route_id,
         admitted,reject_reasons,quality_metrics)
        VALUES (:graph,:movement,:flight,:pk,:month,:stage,:route,:admitted,
                :reasons,:metrics)
    """).bindparams(bindparam("metrics", type_=JSONB))
    for batch in batched(records, 1000):
        session.execute(sql, list(batch))


@dataclass(frozen=True, slots=True)
class TimingEvidence:
    pk: int
    movement: str
    event: datetime
    stand: str | None
    runway: str | None
    wheel: datetime | None
    boundary: datetime | None
    block: datetime | None
    source: str
    method: str | None
    lower: str | None
    upper: str | None
    peer: int | None


_TIMING_POOL_WHERE = """
FROM public.flight_surface_profiles p
JOIN public.flights f USING (flight_pk)
WHERE p.timing_graph_id = :graph
  AND p.screening_graph_id = :graph
  AND p.airport = :airport
  AND p.track_role = 'single'
  AND p.sample_tier IS NOT NULL
  AND p.sample_tier <> 'shared_track'
  AND p.timing_updated_at = f.updated_at
  AND p.screening_updated_at = f.updated_at
  AND p.movement = f.movement
  AND CASE WHEN f.movement = 'arrival' THEN f.dst_name ELSE f.org_name END = :airport
"""


def timing_pool(session: Session, graph: str, airport: str) -> tuple[str, Iterator[TimingEvidence]]:
    scope = dict(graph=graph, airport=airport)
    summary = session.execute(
        text(
            "SELECT count(*), max(p.timing_computed_at) " + _TIMING_POOL_WHERE
        ),
        scope,
    ).one()
    count, latest = summary
    if not count:
        raise ValueError("no current timing evidence for PEK")
    revision = f"{count}:{latest.isoformat() if latest else ''}"
    records = session.execute(
        text(
            """
        SELECT p.flight_pk,
               p.movement,
               CASE WHEN p.movement = 'arrival'
                    THEN f.actual_arr ELSE f.actual_dep END AS event_time,
               nullif(upper(trim(f.stand)), '') AS stand,
               coalesce(
                   nullif(upper(trim(f.runway)), ''),
                   nullif(upper(trim(p.timing_evidence->>'runway')), '')
               ) AS runway,
               coalesce(p.aldt, p.atot) AS wheel,
               coalesce(p.runway_exit, p.runway_entry) AS boundary,
               coalesce(p.aibt, p.aobt) AS block_time,
               p.block_source_tier,
               coalesce(p.timing_evidence->'runway_exit',
                        p.timing_evidence->'runway_entry')->>'method',
               coalesce(p.timing_evidence->'runway_exit',
                        p.timing_evidence->'runway_entry')->>'lower',
               coalesce(p.timing_evidence->'runway_exit',
                        p.timing_evidence->'runway_entry')->>'upper',
               (p.timing_evidence->>'peer')::bigint
        """
            + _TIMING_POOL_WHERE
            + " AND (CASE WHEN p.movement = 'arrival'"
            + " THEN f.actual_arr ELSE f.actual_dep END) IS NOT NULL"
        ).execution_options(yield_per=4096),
        scope,
    )
    return revision, (TimingEvidence(*r) for r in records)
