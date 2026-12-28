"""Publish timing and O2 evidence only for a current, reciprocal pair."""

from sqlalchemy import text
from sqlalchemy.orm import Session


def refresh_turnarounds(session: Session, airport: str, graph: str, keys: set[int]) -> None:
    session.execute(
        text("""
        WITH current_pair AS (
          SELECT t.arrival_flight_pk AS pk, pa.aibt, pd.aobt,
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
          JOIN public.flights fa ON fa.flight_pk=t.arrival_flight_pk
          JOIN public.flights fd ON fd.flight_pk=t.departure_flight_pk
          JOIN public.flight_surface_profiles pa ON pa.flight_pk=fa.flight_pk
          JOIN public.flight_surface_profiles pd ON pd.flight_pk=fd.flight_pk
          WHERE fa.flight_pk=ANY(:keys) OR fd.flight_pk=ANY(:keys)
        )
        UPDATE public.flight_turnarounds t
        SET dwell_min=CASE WHEN p.valid AND p.aibt<=p.aobt
              THEN extract(epoch FROM p.aobt-p.aibt)/60 END,
            tow_status=CASE
              WHEN p.valid AND p.decision->>'confidence' IS NOT NULL THEN 'suspected_tow'
              WHEN p.valid AND p.decision IS NOT NULL THEN 'mismatch_unconfirmed'
              WHEN :airport='北京首都' AND t.tow_status='suspected_tow' THEN 'mismatch_unconfirmed'
              ELSE t.tow_status END,
            tow_confidence=CASE WHEN p.valid AND p.decision IS NOT NULL
                 THEN p.decision->>'confidence'
                 WHEN :airport<>'北京首都' THEN t.tow_confidence END,
            reason=CASE WHEN p.valid AND p.decision IS NOT NULL
                 THEN 'o2/' || (p.decision->>'reason')
                 WHEN :airport='北京首都' AND (t.tow_status='suspected_tow' OR t.reason LIKE 'o2/%')
                 THEN 'awaiting_timing'
                 ELSE t.reason END
        FROM current_pair p WHERE t.arrival_flight_pk=p.pk
        """),
        {"keys": sorted(keys), "graph": graph, "airport": airport},
    )
