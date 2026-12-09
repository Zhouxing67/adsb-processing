"""Read current match-derived OD suggestions and persisted direct-write decisions."""

from sqlalchemy import BigInteger, Boolean, Text, text
from sqlalchemy.sql.selectable import Subquery

_CANDIDATE_SQL = r"""
WITH candidates AS (
    SELECT f.flight_pk, f.movement, f.flight_id, m.graph_id, endpoint.field,
           endpoint.value, f.od_review -> endpoint.field AS decision,
           m.edges_json, m.config_json, m.diagnostics, m.coverage_ratio,
           m.max_gap_m, r.status AS route_status,
           CASE
             WHEN i.flight_id IS NOT NULL THEN 'archived'
             WHEN r.status = 'rejected' THEN 'rejected_route'
             WHEN f.stand_count > 1 OR f.conflict_fields ?| ARRAY[
                 CASE f.movement WHEN 'departure' THEN 'dep_stand_position'
                                 ELSE 'arr_stand_position' END,
                 CASE f.movement WHEN 'departure' THEN 'org_runway' ELSE 'dst_runway' END
             ] THEN 'source_conflict'
             WHEN endpoint.field = 'stand' AND f.stand_updated_at IS NOT NULL THEN 'cleared'
             WHEN m.diagnostics->>'stage' IS NULL OR nullif(m.edges_json, '') IS NULL
               OR m.edges_json = '[]' THEN 'missing_evidence'
             WHEN m.diagnostics->>'phase1_result' IN ('label_conflict','direction_mismatch')
               OR jsonb_array_length(m.diagnostics->'conflicts') > 0 THEN 'label_conflict'
             WHEN m.diagnostics->>('reported_' || endpoint.field) IS NOT NULL
               OR (m.diagnostics->>'stage' = 'trajectory' AND (
                   (m.diagnostics->>'reported_stand') IS DISTINCT FROM
                   nullif(trim(CASE WHEN f.od_review->'stand'->>'written' = 'true'
                       AND f.od_review->'stand'->>'value' = f.stand
                       AND f.od_review->'stand'->>'graph_id' = m.graph_id
                       AND m.stand_ref = f.stand THEN NULL ELSE f.stand END), '')
                   OR (m.diagnostics->>'reported_runway') IS DISTINCT FROM
                      nullif(trim(CASE
                        WHEN f.od_review->'runway'->>'written' = 'true'
                         AND f.od_review->'runway'->>'graph_id' = m.graph_id
                         AND f.od_review->'runway'->>'value' = m.runway_ref
                         AND m.runway_ref = CASE f.movement WHEN 'departure'
                             THEN f.org_runway ELSE f.dst_runway END
                        THEN NULL
                        WHEN f.movement = 'departure' THEN f.org_runway ELSE f.dst_runway END), '')
               )) THEN 'previous_label'
             WHEN endpoint.field = 'runway'
              AND endpoint.value !~ '^(0[1-9]|[12][0-9]|3[0-6])[LCR]?$'
               THEN 'ambiguous_runway'
             WHEN m.coverage_ratio IS DISTINCT FROM 1.0 THEN 'coverage'
             WHEN m.diagnostics->>'stage' <> 'trajectory' THEN 'bounded'
             WHEN r.status IS DISTINCT FROM 'verified' THEN 'unverified'
           END AS reason
    FROM public.flight_match_results m
    JOIN public.flights f USING (movement, flight_id)
    LEFT JOIN public.route_library r ON r.route_id = m.route_id AND r.graph_id = m.graph_id
    LEFT JOIN public.match_issues i ON i.movement = f.movement AND i.flight_id = f.flight_id
    CROSS JOIN LATERAL (VALUES
        ('stand', f.stand, m.stand_ref),
        ('runway', CASE f.movement WHEN 'departure' THEN f.org_runway
                                 ELSE f.dst_runway END, m.runway_ref)
    ) endpoint(field, original_value, value)
    WHERE m.graph_id = :candidate_graph AND m.status = 'success'
      AND nullif(trim(endpoint.original_value), '') IS NULL
      AND nullif(trim(endpoint.value), '') IS NOT NULL
), evidence AS (
    SELECT *, md5(jsonb_build_array(graph_id, field, value, edges_json, config_json, diagnostics,
              coverage_ratio, max_gap_m, route_status, reason)::text) AS evidence_id
    FROM candidates
)
SELECT flight_pk, movement, flight_id, graph_id, field, value, reason, evidence_id,
       reason IS NULL OR reason IN ('coverage','bounded','unverified') AS can_accept,
       md5(jsonb_build_array(evidence_id, decision)::text) AS token,
       CASE WHEN decision->>'evidence' = evidence_id THEN decision->>'action'
            WHEN decision IS NOT NULL THEN 'recheck'
            WHEN reason IS NULL THEN 'ready' ELSE 'pending' END AS state
FROM evidence
UNION ALL
SELECT f.flight_pk, f.movement, f.flight_id, d.decision->>'graph_id' AS graph_id,
       d.field, d.decision->>'value' AS value, NULL AS reason,
       d.decision->>'evidence' AS evidence_id, false AS can_accept,
       md5(d.decision::text) AS token, 'accepted' AS state
FROM public.flights f
CROSS JOIN LATERAL jsonb_each(coalesce(f.od_review, '{}'::jsonb)) d(field, decision)
WHERE d.decision->>'graph_id' = :candidate_graph
  AND d.decision->>'action' = 'accepted' AND d.decision->>'written' = 'true'
  AND d.decision->>'value' = CASE d.field WHEN 'stand' THEN f.stand
      WHEN 'runway' THEN CASE f.movement WHEN 'departure' THEN f.org_runway
                                        WHEN 'arrival' THEN f.dst_runway END END

"""


def candidate_rows(graph: str | None) -> Subquery:
    """Project candidates without a database view or substituted flight field values."""
    return (
        text(_CANDIDATE_SQL)
        .bindparams(candidate_graph=graph)
        .columns(
            flight_pk=BigInteger(),
            movement=Text(),
            flight_id=Text(),
            graph_id=Text(),
            field=Text(),
            value=Text(),
            reason=Text(),
            evidence_id=Text(),
            can_accept=Boolean(),
            token=Text(),
            state=Text(),
        )
        .subquery("od_candidates")
    )
