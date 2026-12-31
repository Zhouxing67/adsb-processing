"""Read graph-scoped fallback inputs and replace offline inference results."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import batched
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from adsb_processing.db.record_batch import execute_batch

from .header import RUNWAY_SQL, STAND_SQL
from .reference_quality import MatchInput, _row_to_match_input, inputs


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
    sql = text(f"""
        SELECT
            m.movement,
            m.flight_id,
            f.flight_pk,
            coalesce(f.source_month, 'unknown') AS source_month,
            m.status,
            m.route_id,
            coalesce(m.diagnostics->>'stage', 'unknown') AS stage,
            {STAND_SQL} AS stand_ref,
            {RUNWAY_SQL} AS runway_ref,
            (f.conflict_fields ?| array['stand', 'runway']
                OR m.diagnostics->>'phase1_result' = 'label_conflict'
                OR coalesce(m.diagnostics->'conflicts', '[]'::jsonb) <> '[]'::jsonb) AS conflict,
            r.status AS route_status,
            r.anomaly_status,
            (r.route_id IS NOT NULL AND m.stand_ref = r.stand_ref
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
            r.total_length_m AS matched_length,
            m.stand_ref AS matched_stand,
            m.runway_ref AS matched_runway,
            q.reject_reasons AS reasons,
            m.failure_type,
            (m.diagnostics->>'phase1_result' = 'direction_mismatch') AS direction_conflict,
            ((CASE WHEN m.movement = 'arrival' THEN p.timing_evidence->'runway_exit'
                  ELSE p.timing_evidence->'runway_entry' END)->'reasons'
                ?| ARRAY['multiple_crossings', 'disagreeing_bounds']) AS timing_conflict,
            (((p.timing_evidence ? 'stand') AND
               p.timing_evidence->>'stand' IS DISTINCT FROM {STAND_SQL})
             OR ((p.timing_evidence ? 'runway') AND
               p.timing_evidence->>'runway' IS DISTINCT FROM {RUNWAY_SQL}))
                AS timing_mismatch,
            (p.timing_evidence->'reasons' <> '[]'::jsonb) AS timing_risk
        FROM public.flight_surface_routes q
        JOIN public.flight_match_results m USING (graph_id, movement, flight_id)
        JOIN public.flights f ON f.flight_pk = q.flight_pk
        LEFT JOIN public.route_library r ON r.route_id = m.route_id AND r.graph_id = m.graph_id
        LEFT JOIN public.flight_surface_profiles p ON p.flight_pk = f.flight_pk
        LEFT JOIN public.flight_turnarounds pa
            ON m.movement = 'arrival' AND pa.arrival_flight_pk = f.flight_pk
        LEFT JOIN public.flight_turnarounds pd
            ON m.movement = 'departure' AND pd.departure_flight_pk = f.flight_pk
        WHERE q.graph_id = :graph
          AND CASE WHEN f.movement = 'arrival' THEN f.dst_name ELSE f.org_name END = :airport
          AND NOT q.admitted
          AND (m.status = 'failed' OR (q.stage IN ('trajectory', 'od_bounded')
               AND q.reject_reasons && ARRAY['low_coverage', 'coverage_gap', 'few_points',
                                             'few_positions', 'little_movement']))
        """).execution_options(yield_per=4096)
    for row in session.execute(sql, dict(graph=graph, airport=airport)).mappings():
        yield Target(
            _row_to_match_input(row),
            tuple(row["reasons"]),
            row["failure_type"],
            bool(row["direction_conflict"]),
            bool(row["timing_conflict"]),
            bool(row["timing_mismatch"]),
            bool(row["timing_risk"]),
        )


def replace_results(
    session: Session, graph: str, rows: Iterable[dict[str, Any]], *, algorithm: str | None = None
) -> None:
    update = text("""
        UPDATE public.flight_surface_routes q
        SET inferred_stem_id = r.stem_id,
            inferred_route_id = r.route_id,
            inferred_link_id = r.link_id,
            inference_method = r.method,
            confidence_grade = r.grade,
            inference_reason = r.reason,
            inference_metrics = r.metrics,
            is_released_candidate = false,
            inference_computed_at = now()
        FROM json_to_recordset(CAST(:rows AS json)) AS r(
            graph text, movement text, flight_id text, stem_id text, route_id text,
            link_id text, method text, grade text, reason text, metrics jsonb
        )
        WHERE q.graph_id = r.graph AND q.movement = r.movement AND q.flight_id = r.flight_id
        RETURNING q.flight_pk
    """)
    inferred_version: str | None = algorithm
    written: list[int] = []
    for batch in batched(rows, 1000):
        if inferred_version is None:
            inferred_version = batch[0]["metrics"].get("version")
        written.extend(execute_batch(session, update, batch).scalars())
    # A repeat run may have lost targets, including all of them. Clear only those
    # old results, leaving untouched reference rows and freshly written rows alone.
    # Before ANALYZE sees the new results, a correlated anti-join can rescan
    # every written key per target. Keep the non-null key set hashable.
    session.execute(
        text("""
        UPDATE public.flight_surface_routes q
        SET inferred_stem_id = NULL,
            inferred_route_id = NULL,
            inferred_link_id = NULL,
            inference_method = NULL,
            confidence_grade = NULL,
            inference_reason = NULL,
            inference_metrics = '{}'::jsonb,
            is_released_candidate = false,
            inference_computed_at = NULL
        WHERE graph_id = :g AND q.flight_pk NOT IN (
            SELECT w.pk FROM unnest(CAST(:written AS bigint[])) AS w(pk)
            WHERE w.pk IS NOT NULL
        ) AND (
            inference_computed_at IS NOT NULL OR is_released_candidate
            OR inferred_stem_id IS NOT NULL OR inferred_route_id IS NOT NULL
            OR inferred_link_id IS NOT NULL OR inference_method IS NOT NULL
            OR confidence_grade IS NOT NULL OR inference_reason IS NOT NULL
            OR inference_metrics <> '{}'::jsonb
        )
        """),
        {"g": graph, "written": written},
    )
    session.execute(
        text("""
        UPDATE public.surface_builds
        SET inference_algorithm = :alg,
            inference_released = false,
            inference_built_at = now()
        WHERE graph_id = :g
        """),
        {"g": graph, "alg": inferred_version},
    )


def release_inferences(session: Session, graph: str, algorithm: str) -> int:
    """Mark eligible high-confidence same-OD inferences as released workbench candidates."""
    session.execute(
        text("""
        UPDATE public.surface_builds
        SET inference_algorithm = :alg, inference_released = true
        WHERE graph_id = :g
        """),
        {"g": graph, "alg": algorithm},
    )
    session.execute(
        text("""
        UPDATE public.flight_surface_routes
        SET is_released_candidate = coalesce(
            inference_method = 'same_od_track'
            AND confidence_grade = 'high'
            AND inference_metrics->>'version' = :alg
            AND inference_metrics->>'match_status' = 'success',
            false
        )
        WHERE graph_id = :g
        """),
        {"g": graph, "alg": algorithm},
    )
    return int(
        session.scalar(
            text("""
            SELECT count(*) FROM public.flight_surface_routes
            WHERE graph_id = :g AND is_released_candidate
            """),
            {"g": graph},
        )
        or 0
    )


@dataclass(slots=True)
class Evidence:
    """One C2 review, kept distinct from its physical route binding."""

    match: MatchInput
    admitted: bool
    route: str | None
    review: dict[str, Any]
    reasons: tuple[str, ...]
    peer: int | None = None
    stand_conflict: bool = False
    runway_conflict: bool = False
    candidate: str | None = None
    diagnostic_runway: str | None = None
    peer_stand: str | None = None
    failure: str | None = None


# Keep absent keys absent: a present JSON null suppresses window completion.
_PREDICTION_REVIEW = """
    (SELECT coalesce(jsonb_object_agg(k, q.quality_metrics -> k), '{}'::jsonb)
     FROM unnest(ARRAY['source_flags', 'block_epoch', 'boundary_epoch',
                       'review_reasons', 'first_round']) AS fields(k)
     WHERE q.quality_metrics ? k)
"""


def evidence(
    session: Session, graph: str, airport: str, *, for_prediction: bool = False
) -> dict[int, Evidence]:
    review = _PREDICTION_REVIEW if for_prediction else "q.quality_metrics"
    matches = {m.flight_pk: m for m in inputs(session, graph, airport)}
    rows = session.execute(
        text(f"""
        SELECT q.flight_pk,q.admitted,q.physical_route_id,{review},q.reject_reasons,
          coalesce(a.departure_flight_pk,b.arrival_flight_pk),
          f.conflict_fields ? 'stand',f.conflict_fields ? 'runway',
          CASE WHEN e.stand_source='paired_turnaround'
             AND coalesce(a.reason,b.reason)='target_supported'
             AND e.screening_evidence->>'support'='near_transition'
             AND pe.screening_updated_at=p.updated_at AND pe.screening_graph_id=q.graph_id
             AND pe.airport=:airport AND upper(trim(p.stand))=e.stand_candidate
             THEN e.stand_candidate END,
          nullif(upper(trim(m.diagnostics->'decoded_od'->>'runway')),''),
          nullif(upper(trim(p.stand)),''),m.failure_type
        FROM public.flight_surface_routes q
        JOIN public.flight_match_results m USING(graph_id,movement,flight_id)
        JOIN public.flights f ON f.flight_pk=q.flight_pk
        LEFT JOIN public.flight_turnarounds a ON a.arrival_flight_pk=q.flight_pk
        LEFT JOIN public.flight_turnarounds b ON b.departure_flight_pk=q.flight_pk
        LEFT JOIN public.flight_surface_profiles e ON e.flight_pk=f.flight_pk
        LEFT JOIN public.flights p
               ON p.flight_pk=coalesce(a.departure_flight_pk,b.arrival_flight_pk)
        LEFT JOIN public.flight_surface_profiles pe ON pe.flight_pk=p.flight_pk
        WHERE q.graph_id=:g AND CASE WHEN f.movement='arrival'
           THEN f.dst_name ELSE f.org_name END=:airport
    """).execution_options(yield_per=4096),
        dict(g=graph, airport=airport),
    )
    return {
        pk: Evidence(matches[pk], admitted, route, metrics, tuple(reasons), *extra)
        for pk, admitted, route, metrics, reasons, *extra in rows
    }


def unprocessed(session: Session, graph: str, airport: str) -> int:
    return int(
        session.scalar(
            text("""
        SELECT count(*) FROM public.flights f
        WHERE CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END=:airport
        AND NOT EXISTS (SELECT FROM public.flight_match_results m
          WHERE m.graph_id=:g AND m.flight_id=f.flight_id AND m.movement=f.movement)
    """),
            dict(g=graph, airport=airport),
        )
        or 0
    )
