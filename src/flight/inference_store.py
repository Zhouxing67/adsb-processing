"""Read graph-scoped fallback inputs and replace offline inference results."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import batched
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from .reference_quality import MatchInput


@dataclass(frozen=True, slots=True)
class Target:
    match: MatchInput
    reasons: tuple[str, ...]
    failure: str | None
    direction_conflict: bool
    timing_conflict: bool
    timing_mismatch: bool
    timing_risk: bool


def targets(session: Session, graph: str, airport: str) -> Iterator[Target]:
    # A successful match with only a donor eligibility restriction stays untouched.
    sql = text("""
        SELECT i.*,q.reasons,m.failure_type,
               m.diagnostics->>'phase1_result'='direction_mismatch' AS direction_conflict,
               (CASE WHEN i.movement='arrival' THEN t.evidence_json->'runway_exit'
                     ELSE t.evidence_json->'runway_entry' END)->'reasons'
                   ?| ARRAY['multiple_crossings','disagreeing_bounds'] AS timing_conflict,
               ((t.evidence_json ? 'stand' AND
                  t.evidence_json->>'stand' IS DISTINCT FROM i.stand_ref)
                OR (t.evidence_json ? 'runway' AND
                  t.evidence_json->>'runway' IS DISTINCT FROM i.runway_ref)) AS timing_mismatch,
               t.evidence_json->'reasons' <> '[]'::jsonb AS timing_risk
        FROM public._reference_inputs i
        JOIN public._flight_match_quality q USING(graph_id,movement,flight_id,flight_pk)
        JOIN public.flight_match_results m USING(graph_id,movement,flight_id)
        LEFT JOIN public.flight_surface_timings t USING(flight_pk)
        WHERE i.graph_id=:graph AND i.airport=:airport AND NOT q.admitted
          AND (i.status='failed' OR (i.stage IN ('trajectory','od_bounded')
               AND q.reasons && ARRAY['low_coverage','coverage_gap','few_points',
                                      'few_positions','little_movement']))
        """).execution_options(yield_per=4096)
    for row in session.execute(sql, dict(graph=graph, airport=airport)).mappings():
        fields = dict(row)
        fields.pop("airport")
        fields.pop("graph_id")
        reasons = tuple(fields.pop("reasons"))
        failure = fields.pop("failure_type")
        conflict = bool(fields.pop("direction_conflict"))
        timing_conflict = bool(fields.pop("timing_conflict"))
        mismatch = bool(fields.pop("timing_mismatch"))
        risk = bool(fields.pop("timing_risk"))
        yield Target(
            MatchInput(**fields), reasons, failure, conflict, timing_conflict, mismatch, risk
        )


def replace_results(session: Session, graph: str, rows: Iterable[dict[str, Any]]) -> None:
    session.execute(
        text("DELETE FROM public._flight_route_inferences WHERE graph_id=:g"), {"g": graph}
    )
    insert = text("""
        INSERT INTO public._flight_route_inferences
        (graph_id,movement,flight_id,stem_id,route_id,link_id,inference_method,
         confidence_grade,reason_code,metrics_json)
        VALUES (:graph,:movement,:flight_id,:stem_id,:route_id,:link_id,:method,
                :grade,:reason,:metrics)
    """).bindparams(bindparam("metrics", type_=JSONB))
    for batch in batched(rows, 1000):
        session.execute(insert, list(batch))
