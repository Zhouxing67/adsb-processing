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


def inputs(session: Session, graph: str, airport: str) -> Iterator[MatchInput]:
    sql = text("""SELECT i.*,f.start_time,f.end_time,coalesce(f.number,'') AS number,
                  CASE WHEN f.movement='arrival' THEN f.actual_arr
                       ELSE f.actual_dep END AS event_time,
                  t.evidence_json->'reasons' AS timing_flags,
                  t.evidence_json->>'runway' AS time_axis,
                  m.total_length_m AS matched_length, m.stand_ref AS matched_stand,
                  m.runway_ref AS matched_runway,
                  CASE WHEN m.route_id IS NULL AND m.status='success'
                       THEN m.edges_json END AS unbound_edges
                FROM public._reference_inputs i
                JOIN public.flights f ON f.flight_pk=i.flight_pk
                JOIN public.flight_match_results m ON m.graph_id=i.graph_id
                    AND m.flight_id=i.flight_id AND m.movement=i.movement
                LEFT JOIN public.flight_surface_timings t ON t.flight_pk=i.flight_pk
                WHERE i.graph_id=:graph AND i.airport=:airport""").execution_options(yield_per=4096)
    for row in session.execute(sql, dict(graph=graph, airport=airport)).mappings():
        yield MatchInput(**{k: v for k, v in row.items() if k not in ("airport", "graph_id")})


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
        revision=m.source_revision,
        admitted=not reasons,
        reasons=reasons,
        metrics=metrics,
    )


def store_quality(session: Session, records: Iterable[dict[str, Any]]) -> None:
    sql = text("""
        INSERT INTO public._flight_match_quality
        (graph_id,movement,flight_id,flight_pk,source_month,stage,route_id,
         source_revision,admitted,reasons,metrics)
        VALUES (:graph,:movement,:flight,:pk,:month,:stage,:route,:revision,:admitted,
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


def timing_pool(session: Session, graph: str, airport: str) -> tuple[str, Iterator[TimingEvidence]]:
    scope = dict(graph=graph, airport=airport)
    revision = session.scalar(
        text("""
        SELECT revision FROM public._reference_pool_versions
        WHERE graph_id=:graph AND airport=:airport
    """),
        scope,
    )
    if not revision:
        raise ValueError("no current timing evidence for PEK")
    records = session.execute(
        text("""
        SELECT flight_pk,movement,event_time,stand,runway,wheel,boundary,block_time,
               block_source_tier,edge->>'method',edge->>'lower',edge->>'upper',peer
        FROM public._reference_timing_pool
        WHERE graph_id=:graph AND airport=:airport AND event_time IS NOT NULL
    """).execution_options(yield_per=4096),
        scope,
    )
    return revision, (TimingEvidence(*r) for r in records)
