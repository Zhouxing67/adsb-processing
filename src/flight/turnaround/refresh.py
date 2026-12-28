"""Publish timing and O2 evidence only for a current, reciprocal pair."""

from sqlalchemy import text
from sqlalchemy.orm import Session


def refresh_turnarounds(session: Session, airport: str, graph: str, keys: set[int]) -> None:
    session.execute(
        text("""
        WITH current_pair AS (
          SELECT t.arrival_flight_pk AS pk, a.aibt, d.aobt,
                 a.evidence_json->'stand_change' AS decision,
                 (a.evidence_json->>'peer')::bigint=fd.flight_pk
                 AND (d.evidence_json->>'peer')::bigint=fa.flight_pk
                 AND a.graph_id=:graph AND d.graph_id=:graph
                 AND a.airport=:airport AND d.airport=:airport
                 AND ea.graph_id=:graph AND ed.graph_id=:graph
                 AND ea.source_updated_at=fa.updated_at AND ed.source_updated_at=fd.updated_at
                 AND a.source_updated_at=fa.updated_at AND d.source_updated_at=fd.updated_at
                 AND ea.track_role='single' AND ed.track_role='single' AS valid
          FROM public.flight_turnarounds t
          JOIN public.flights fa ON fa.flight_pk=t.arrival_flight_pk
          JOIN public.flights fd ON fd.flight_pk=t.departure_flight_pk
          JOIN public.flight_enrichments ea ON ea.flight_pk=fa.flight_pk
          JOIN public.flight_enrichments ed ON ed.flight_pk=fd.flight_pk
          LEFT JOIN public.flight_surface_timings a ON a.flight_pk=fa.flight_pk
          LEFT JOIN public.flight_surface_timings d ON d.flight_pk=fd.flight_pk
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
