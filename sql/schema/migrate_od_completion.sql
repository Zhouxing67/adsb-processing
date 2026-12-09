-- One-time transition from projected accepted values to authoritative flight fields.
-- The old view is consulted before it is removed; stale/recheck decisions are not applied.
LOCK TABLE public.flights IN SHARE ROW EXCLUSIVE MODE;

DO $migration$
BEGIN
    IF to_regclass('public.flight_od_candidates') IS NOT NULL AND EXISTS (
        SELECT 1 FROM public.flights
        WHERE od_review -> 'stand' ->> 'action' = 'accepted'
           OR od_review -> 'runway' ->> 'action' = 'accepted'
    ) THEN
        WITH accepted AS (
            SELECT c.flight_pk, c.field, c.value,
                   (f.od_review -> c.field) ||
                       jsonb_build_object('written', true, 'previous_value',
                           CASE c.field WHEN 'stand' THEN f.stand
                           WHEN 'runway' THEN CASE f.movement WHEN 'departure' THEN f.org_runway
                                                             ELSE f.dst_runway END END,
                           'previous_stand_count', f.stand_count,
                           'previous_stand_updated_at', f.stand_updated_at) AS decision
            FROM public.flight_od_candidates c
            JOIN public.flights f USING (flight_pk)
            WHERE c.state = 'accepted'
              AND f.od_review -> c.field ->> 'graph_id' = c.graph_id
        ), by_flight AS (
            SELECT flight_pk,
                   max(value) FILTER (WHERE field = 'stand') AS stand,
                   max(value) FILTER (WHERE field = 'runway') AS runway,
                   jsonb_object_agg(field, decision) AS decisions
            FROM accepted GROUP BY flight_pk
        )
        UPDATE public.flights f
        SET stand = CASE WHEN a.stand IS NOT NULL AND nullif(trim(f.stand), '') IS NULL
                             THEN a.stand ELSE f.stand END,
            stand_count = CASE WHEN nullif(trim(f.stand), '') IS NULL AND a.stand IS NOT NULL
                               THEN 1 ELSE f.stand_count END,
            stand_updated_at = CASE WHEN nullif(trim(f.stand), '') IS NULL AND a.stand IS NOT NULL
                                    THEN now() ELSE f.stand_updated_at END,
            org_runway = CASE WHEN f.movement = 'departure' AND a.runway IS NOT NULL
                               AND nullif(trim(f.org_runway), '') IS NULL
                              THEN a.runway ELSE f.org_runway END,
            dst_runway = CASE WHEN f.movement = 'arrival' AND a.runway IS NOT NULL
                               AND nullif(trim(f.dst_runway), '') IS NULL
                              THEN a.runway ELSE f.dst_runway END,
            od_review = coalesce(f.od_review, '{}'::jsonb) || a.decisions,
            updated_at = now()
        FROM by_flight a WHERE f.flight_pk = a.flight_pk;
    END IF;
END
$migration$;

DROP VIEW IF EXISTS public.flight_od_candidates;
