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


def inputs(session: Session, graph: str, airport: str) -> Iterator[MatchInput]:
    sql = text("""SELECT * FROM public._reference_inputs
                WHERE graph_id=:graph AND airport=:airport""").execution_options(yield_per=4096)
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
