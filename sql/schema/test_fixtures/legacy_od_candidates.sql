-- Minimal legacy projection output for the direct-write migration regression test.
CREATE VIEW public.flight_od_candidates AS
SELECT f.flight_pk, d.field, d.decision->>'value' AS value,
       d.decision->>'action' AS state, d.decision->>'graph_id' AS graph_id
FROM public.flights f
CROSS JOIN LATERAL jsonb_each(coalesce(f.od_review, '{}'::jsonb)) d(field, decision);
