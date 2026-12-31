"""Publish timing and O2 evidence only for a current, reciprocal pair."""

import logging
from time import perf_counter

from sqlalchemy import text
from sqlalchemy.orm import Session


def refresh_turnarounds(session: Session, airport: str, graph: str, keys: set[int]) -> None:
    # Join both indexed endpoints separately. A pair must be refreshed only once
    # even when both endpoints were selected (including a full airport rebuild).
    if not keys:
        return
    started = perf_counter()
    session.execute(
        text("""
        WITH selected AS (
          SELECT unnest(CAST(:keys AS bigint[])) AS pk
        ), affected AS (
          SELECT arrival_flight_pk FROM public.flight_turnarounds
          JOIN selected ON pk = arrival_flight_pk
          UNION
          SELECT arrival_flight_pk FROM public.flight_turnarounds
          JOIN selected ON pk = departure_flight_pk
        ), current_pair AS (
          SELECT t.arrival_flight_pk AS pk, pa.aibt, pd.aobt,
                 t.tow_status, t.tow_confidence, t.reason,
                 pa.timing_evidence->'stand_change' AS decision,
                 (pa.timing_evidence->>'peer')::bigint=fd.flight_pk
                 AND (pd.timing_evidence->>'peer')::bigint=fa.flight_pk
                 AND pa.timing_graph_id=:graph AND pd.timing_graph_id=:graph
                 AND pa.airport=:airport AND pd.airport=:airport
                 AND pa.screening_graph_id=:graph AND pd.screening_graph_id=:graph
                 AND pa.screening_updated_at=fa.updated_at AND pd.screening_updated_at=fd.updated_at
                 AND pa.timing_updated_at=fa.updated_at AND pd.timing_updated_at=fd.updated_at
                 AND pa.track_role='single' AND pd.track_role='single'
                 AND pa.sample_tier IS NOT NULL AND pd.sample_tier IS NOT NULL AS valid
          FROM public.flight_turnarounds t
          JOIN affected USING (arrival_flight_pk)
          JOIN public.flights fa ON fa.flight_pk=t.arrival_flight_pk
          JOIN public.flights fd ON fd.flight_pk=t.departure_flight_pk
          JOIN public.flight_surface_profiles pa ON pa.flight_pk=fa.flight_pk
          JOIN public.flight_surface_profiles pd ON pd.flight_pk=fd.flight_pk
        ), refreshed AS (
          SELECT p.pk, CASE WHEN p.valid AND p.aibt<=p.aobt
              THEN extract(epoch FROM p.aobt-p.aibt)/60 END AS dwell,
            CASE
              WHEN p.valid AND p.decision->>'confidence' IS NOT NULL THEN 'suspected_tow'
              WHEN p.valid AND p.decision IS NOT NULL THEN 'mismatch_unconfirmed'
              WHEN :airport='北京首都' AND p.tow_status='suspected_tow' THEN 'mismatch_unconfirmed'
              ELSE p.tow_status END AS status,
            CASE WHEN p.valid AND p.decision IS NOT NULL
                 THEN p.decision->>'confidence'
                 WHEN :airport<>'北京首都' THEN p.tow_confidence END AS confidence,
            CASE WHEN p.valid AND p.decision IS NOT NULL
                 THEN 'o2/' || (p.decision->>'reason')
                 WHEN :airport='北京首都' AND (p.tow_status='suspected_tow' OR p.reason LIKE 'o2/%')
                 THEN 'awaiting_timing'
                 ELSE p.reason END AS reason
          FROM current_pair p
        )
        UPDATE public.flight_turnarounds t
        SET dwell_min=r.dwell, tow_status=r.status, tow_confidence=r.confidence, reason=r.reason
        FROM refreshed r WHERE t.arrival_flight_pk=r.pk
          AND (t.dwell_min,t.tow_status,t.tow_confidence,t.reason)
              IS DISTINCT FROM (r.dwell::double precision,r.status,r.confidence,r.reason)
        """),
        {"keys": sorted(keys), "graph": graph, "airport": airport},
    )
    logging.getLogger(__name__).info("turnaround.refresh %.3fs", perf_counter() - started)
