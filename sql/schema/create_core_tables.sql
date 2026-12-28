-- =============================================================================
-- 核心业务表 DDL（PostgreSQL）
-- 适用场景：初始化新库的业务表与索引。
-- 约定：
--   1. 所有表名与列名统一使用小写蛇形命名，位于 public schema。
--   2. 所有时间列统一使用 TIMESTAMPTZ（绝对时刻，原始北京时间按 Asia/Shanghai 解析）。
--   3. groundspeed 单位为节（kt），在入库前清洗阶段完成 km/h -> kt 换算。
--   4. 航班静态元数据与机位（stand）独立存于 public.flights，
--      与原始轨迹点表 public.adsb_observations 解耦。
-- =============================================================================

CREATE TABLE IF NOT EXISTS public.flights (
    flight_pk             BIGSERIAL PRIMARY KEY,
    movement              TEXT NOT NULL CHECK (movement IN ('arrival', 'departure')),
    flight_id             TEXT NOT NULL,
    number                TEXT,
    a_num                 TEXT,
    r_type                TEXT,
    org_name              TEXT,
    dst_name              TEXT,
    org_runway            TEXT,
    dst_runway            TEXT,
    org_stand             TEXT,
    dst_stand             TEXT,
    runway                TEXT,
    stand                 TEXT,
    sche_dep              TIMESTAMPTZ,
    sche_arr              TIMESTAMPTZ,
    actual_dep            TIMESTAMPTZ,
    actual_arr            TIMESTAMPTZ,
    start_time            TIMESTAMPTZ,
    end_time              TIMESTAMPTZ,
    point_count           INTEGER NOT NULL DEFAULT 0,
    effective_point_count INTEGER NOT NULL DEFAULT 0,
    conflict_fields       JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (
            jsonb_typeof(conflict_fields) = 'object'
            AND (conflict_fields - 'stand' - 'runway') = '{}'::jsonb
        ),
    od_review             JSONB,
    source_month          TEXT,
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (movement, flight_id)
);

CREATE INDEX IF NOT EXISTS idx_flights_start_time
ON public.flights (start_time)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_point_count
ON public.flights (point_count)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_stand
ON public.flights (stand)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_runway
ON public.flights (runway)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

-- Keep legacy padded OD values searchable without changing their stored spelling.
CREATE INDEX IF NOT EXISTS idx_flights_effective_stand
ON public.flights (NULLIF(btrim(stand), ''), movement, flight_id)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_effective_runway
ON public.flights (NULLIF(btrim(runway), ''), movement, flight_id)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.adsb_observations (
    observation_id BIGSERIAL PRIMARY KEY,
    flight_pk     BIGINT NOT NULL,
    ts            TIMESTAMPTZ NOT NULL,
    rk            BIGINT,
    longitude     DOUBLE PRECISION NOT NULL,
    latitude      DOUBLE PRECISION NOT NULL,
    altitude      REAL,
    groundspeed   REAL,
    vertical_rate REAL,
    track         REAL,
    source_month  TEXT,
    deleted       BOOLEAN NOT NULL DEFAULT FALSE,
    CONSTRAINT chk_adsb_observations_rk_not_null CHECK (deleted OR rk IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_adsb_observations_flight_rk
ON public.adsb_observations (flight_pk, rk, observation_id)
WHERE NOT deleted;

-- Raw detail includes deleted observations in timestamp order.
CREATE INDEX IF NOT EXISTS idx_adsb_observations_raw_flight_ts
ON public.adsb_observations (flight_pk, ts, observation_id);

CREATE INDEX IF NOT EXISTS idx_adsb_observations_source_month
ON public.adsb_observations (source_month)
WHERE source_month IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.ingest_batches (
    source_month TEXT PRIMARY KEY,
    source_file  TEXT NOT NULL,
    imported_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    arr_rows     BIGINT NOT NULL,
    arr_flights  BIGINT NOT NULL,
    dep_rows     BIGINT NOT NULL,
    dep_flights  BIGINT NOT NULL,
    note         TEXT
);

CREATE TABLE IF NOT EXISTS public.issues (
    issue_id   TEXT PRIMARY KEY DEFAULT 'iss-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 16),
    movement   TEXT NOT NULL CHECK (movement IN ('arrival', 'departure')),
    flight_id  TEXT NOT NULL,
    reason     TEXT,
    graph_id   TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (movement, flight_id)
);

CREATE TABLE IF NOT EXISTS public.route_library (
    route_id              TEXT PRIMARY KEY,
    graph_id              TEXT NOT NULL,
    movement              TEXT NOT NULL CHECK (movement IN ('arrival', 'departure')),
    stand_ref             TEXT NOT NULL,
    runway_ref            TEXT NOT NULL CONSTRAINT chk_route_library_runway_ref_not_blank CHECK (btrim(runway_ref) <> ''),
    runway_interface_node TEXT NOT NULL,
    edges_json            TEXT NOT NULL,
    edge_count            INTEGER NOT NULL,
    total_length_m        DOUBLE PRECISION NOT NULL,
    status                TEXT NOT NULL DEFAULT 'candidate',
    source                TEXT NOT NULL DEFAULT 'matched',
    note                  TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Upgrade existing libraries as well as new installations. Existing rows are unchecked.
ALTER TABLE public.route_library
    ADD COLUMN IF NOT EXISTS anomaly_status TEXT NOT NULL DEFAULT 'unchecked'
        CHECK (anomaly_status IN ('unchecked', 'passed', 'anomalous')),
    ADD COLUMN IF NOT EXISTS anomaly_reasons JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(anomaly_reasons) = 'array');

CREATE INDEX IF NOT EXISTS idx_route_library_od
ON public.route_library (graph_id, movement, stand_ref, runway_ref);

CREATE INDEX IF NOT EXISTS idx_route_library_graph_status
ON public.route_library (graph_id, status);

CREATE TABLE IF NOT EXISTS public.flight_match_results (
    graph_id          TEXT NOT NULL,
    movement          TEXT NOT NULL CHECK (movement IN ('arrival', 'departure')),
    flight_id         TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('success', 'failed')),
    phase1_succeeded  BOOLEAN,
    phase2_succeeded  BOOLEAN,
    diagnostics       JSONB,
    failure_type      TEXT,
    error_kind        TEXT,
    reason            TEXT,
    stand_ref         TEXT,
    runway_ref        TEXT,
    edges_json        TEXT,
    edge_count        INTEGER,
    total_length_m    DOUBLE PRECISION,
    observation_count INTEGER,
    elapsed_seconds   DOUBLE PRECISION NOT NULL DEFAULT 0,
    config_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
    coverage_ratio    DOUBLE PRECISION,
    max_gap_m         DOUBLE PRECISION,
    route_id          TEXT REFERENCES public.route_library(route_id) ON DELETE SET NULL,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (graph_id, movement, flight_id)
);

CREATE INDEX IF NOT EXISTS idx_flight_match_results_diagnostics
ON public.flight_match_results USING gin (diagnostics jsonb_path_ops)
WHERE diagnostics @> '{"phase1_result":"label_conflict"}'::jsonb;

CREATE INDEX IF NOT EXISTS idx_flight_match_results_flight
ON public.flight_match_results (movement, flight_id);

CREATE INDEX IF NOT EXISTS idx_flight_match_results_graph_status
ON public.flight_match_results (graph_id, status, failure_type);

CREATE INDEX IF NOT EXISTS idx_flight_match_results_graph_od
ON public.flight_match_results (graph_id, movement, stand_ref, runway_ref);

CREATE INDEX IF NOT EXISTS idx_flight_match_results_graph_route
ON public.flight_match_results (graph_id, route_id)
WHERE route_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flight_match_results_route
ON public.flight_match_results (route_id)
WHERE route_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.airports_od (
    odid BIGSERIAL PRIMARY KEY,
    ref  TEXT NOT NULL CONSTRAINT chk_airports_od_ref_not_blank CHECK (btrim(ref) <> ''),
    type TEXT NOT NULL CHECK (type IN ('stand', 'runway')),
    UNIQUE (type, ref)
);

-- Recomputable screening evidence only. Candidates never replace flights.stand.
CREATE TABLE IF NOT EXISTS public.flight_enrichments (
    flight_pk BIGINT PRIMARY KEY REFERENCES public.flights(flight_pk) ON DELETE CASCADE,
    airport TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    source_updated_at TIMESTAMPTZ NOT NULL,
    track_role TEXT NOT NULL CHECK (track_role IN ('single','primary','secondary','unresolved')),
    shared_with_flight_pk BIGINT REFERENCES public.flights(flight_pk) ON DELETE CASCADE,
    unpaired_reason TEXT,
    stand_candidate TEXT,
    stand_source TEXT,
    evidence_json JSONB NOT NULL CHECK (jsonb_typeof(evidence_json) = 'object'),
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((track_role = 'single') = (shared_with_flight_pk IS NULL)),
    CHECK (flight_pk <> shared_with_flight_pk),
    CHECK ((stand_candidate IS NULL) = (stand_source IS NULL)),
    CHECK (stand_candidate IS NULL OR (track_role = 'single' AND unpaired_reason IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_flight_enrichments_airport
ON public.flight_enrichments (airport);

CREATE INDEX IF NOT EXISTS idx_flight_enrichments_peer
ON public.flight_enrichments (shared_with_flight_pk) WHERE shared_with_flight_pk IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.flight_turnarounds (
    arrival_flight_pk BIGINT PRIMARY KEY
        REFERENCES public.flight_enrichments(flight_pk) ON DELETE CASCADE,
    departure_flight_pk BIGINT NOT NULL UNIQUE
        REFERENCES public.flight_enrichments(flight_pk) ON DELETE CASCADE,
    event_gap_min DOUBLE PRECISION NOT NULL CHECK (event_gap_min > 0),
    dwell_min DOUBLE PRECISION CHECK (dwell_min >= 0),
    tow_status TEXT NOT NULL CHECK (tow_status IN
        ('same_stand','suspected_tow','mismatch_unconfirmed','insufficient')),
    tow_confidence TEXT CHECK (tow_confidence IN ('high','medium','low')),
    reason TEXT NOT NULL,
    CHECK (arrival_flight_pk <> departure_flight_pk),
    CHECK ((tow_status = 'suspected_tow') = (tow_confidence IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS public.flight_surface_timings (
    flight_pk BIGINT PRIMARY KEY REFERENCES public.flights(flight_pk) ON DELETE CASCADE,
    airport TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    source_updated_at TIMESTAMPTZ NOT NULL,
    movement TEXT NOT NULL CHECK (movement IN ('arrival','departure')),
    aldt TIMESTAMPTZ, runway_exit TIMESTAMPTZ, aibt TIMESTAMPTZ,
    aobt TIMESTAMPTZ, runway_entry TIMESTAMPTZ, atot TIMESTAMPTZ,
    runway_occupancy_s DOUBLE PRECISION CHECK (runway_occupancy_s >= 0),
    taxi_in_s DOUBLE PRECISION CHECK (taxi_in_s >= 0),
    taxi_out_s DOUBLE PRECISION CHECK (taxi_out_s >= 0),
    surface_taxi_s DOUBLE PRECISION CHECK (surface_taxi_s >= 0),
    block_source_tier TEXT NOT NULL CHECK (block_source_tier IN
        ('reported','track_observed','track_extrapolated','model_estimated','missing')),
    sample_tier TEXT NOT NULL CHECK (sample_tier IN
        ('priority','estimated','turnaround_check','block_check','missing_duration','shared_track')),
    uses_post_hoc_track BOOLEAN NOT NULL,
    uses_paired_turnaround BOOLEAN NOT NULL,
    evidence_json JSONB NOT NULL CHECK (jsonb_typeof(evidence_json)='object'),
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (CASE WHEN movement='arrival' THEN num_nonnulls(aobt,runway_entry,atot,taxi_out_s)=0
                ELSE num_nonnulls(aldt,runway_exit,aibt,taxi_in_s)=0 END)
);

CREATE INDEX IF NOT EXISTS idx_surface_timings_airport_tier
ON public.flight_surface_timings (airport,sample_tier);

-- Phase 1B. The internal rows are replaced in one transaction per graph.
CREATE TABLE IF NOT EXISTS public._reference_build (
    graph_id text PRIMARY KEY, airport text NOT NULL, config jsonb NOT NULL,
    match_count integer NOT NULL, computed_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS public._flight_match_quality (
    graph_id text NOT NULL REFERENCES public._reference_build ON DELETE CASCADE,
    movement text NOT NULL, flight_id text NOT NULL, flight_pk bigint NOT NULL,
    source_month text NOT NULL, stage text NOT NULL, route_id text,
    source_revision text NOT NULL, admitted boolean NOT NULL,
    reasons text[] NOT NULL, metrics jsonb NOT NULL,
    PRIMARY KEY(graph_id,movement,flight_id),
    UNIQUE(graph_id,flight_pk),
    CHECK (admitted = (cardinality(reasons)=0)),
    CHECK (NOT admitted OR (route_id IS NOT NULL AND stage IN ('trajectory','od_bounded')))
);
CREATE INDEX IF NOT EXISTS idx_reference_admitted ON public._flight_match_quality
    (graph_id,route_id) WHERE admitted;
CREATE TABLE IF NOT EXISTS public._route_stems (
    graph_id text NOT NULL REFERENCES public._reference_build ON DELETE CASCADE,
    stem_id text NOT NULL, movement text NOT NULL, runway_ref text NOT NULL,
    apron_group text, edges_json text NOT NULL, PRIMARY KEY(graph_id,stem_id)
);
CREATE TABLE IF NOT EXISTS public._route_links (
    graph_id text NOT NULL REFERENCES public._reference_build ON DELETE CASCADE,
    link_id text NOT NULL, movement text NOT NULL, stand_ref text NOT NULL,
    runway_ref text NOT NULL, apron_group text, edges_json text NOT NULL,
    PRIMARY KEY(graph_id,link_id)
);
CREATE TABLE IF NOT EXISTS public._route_decompositions (
    graph_id text NOT NULL REFERENCES public._reference_build ON DELETE CASCADE,
    route_id text NOT NULL, stem_id text NOT NULL, link_id text, junction_node text,
    reference_count integer NOT NULL CHECK (reference_count>0),
    PRIMARY KEY(graph_id,route_id),
    FOREIGN KEY(graph_id,stem_id) REFERENCES public._route_stems,
    FOREIGN KEY(graph_id,link_id) REFERENCES public._route_links,
    CHECK (link_id IS NULL OR junction_node IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_decompositions_stem
    ON public._route_decompositions (graph_id,stem_id);
CREATE INDEX IF NOT EXISTS idx_decompositions_link
    ON public._route_decompositions (graph_id,link_id);

-- xmin catches replacements even where the imported business timestamp was preserved.
-- Observation edits update flights.updated_at in the same transaction.
CREATE OR REPLACE VIEW public._reference_inputs AS
SELECT m.graph_id,m.movement,m.flight_id,f.flight_pk,
       CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END AS airport,
       concat_ws('/',m.xmin,f.xmin,coalesce(r.xmin::text,'-'),coalesce(e.xmin::text,'-'),
                 coalesce(t.xmin::text,'-'),coalesce(pa.xmin::text,pd.xmin::text,'-'),
                 exact.revision) AS source_revision,
       coalesce(f.source_month,'unknown') AS source_month,m.status,m.route_id,
       coalesce(m.diagnostics->>'stage','unknown') AS stage,
       nullif(upper(trim(f.stand)),'') AS stand_ref,nullif(upper(trim(f.runway)),'') AS runway_ref,
       f.conflict_fields <> '{}'::jsonb OR m.diagnostics->>'phase1_result'='label_conflict'
           OR coalesce(m.diagnostics->'conflicts','[]'::jsonb)<>'[]'::jsonb AS conflict,
       r.status AS route_status,r.anomaly_status,
       m.edges_json=r.edges_json AND m.stand_ref=r.stand_ref AND m.runway_ref=r.runway_ref
           AND m.movement=r.movement AS same_path,
       m.coverage_ratio,m.max_gap_m,e.track_role,coalesce(pa.tow_status,pd.tow_status) AS tow_status,t.sample_tier,
       e.graph_id=m.graph_id AND t.graph_id=m.graph_id AND t.movement=f.movement
           AND e.source_updated_at=f.updated_at AND t.source_updated_at=f.updated_at
           AND e.airport=t.airport AND e.airport=CASE WHEN f.movement='arrival'
                THEN f.dst_name ELSE f.org_name END AS fresh,
       CASE WHEN m.movement='arrival' THEN t.runway_exit ELSE t.runway_entry END AS boundary,
       CASE WHEN m.movement='arrival' THEN t.aibt ELSE t.aobt END AS block_time,
       CASE WHEN m.movement='arrival' THEN t.aldt ELSE t.atot END AS wheel,
       t.block_source_tier,coalesce(t.evidence_json->'runway_exit',t.evidence_json->'runway_entry')
           ->>'source' AS edge_source,
       coalesce(t.evidence_json->'runway_exit',t.evidence_json->'runway_entry')
           ->>'method' AS edge_method,
       coalesce(t.evidence_json->'aibt',t.evidence_json->'aobt')->>'method' AS block_method,
       t.evidence_json->>'includes_deleted_fast'='true' AS fast_deleted,
       exact.ids AS exact_route_ids
FROM public.flight_match_results m JOIN public.flights f USING(movement,flight_id)
LEFT JOIN public.route_library r ON r.route_id=m.route_id AND r.graph_id=m.graph_id
-- A successful unbound match can depend on a library row with no physical bindings.
-- Preserve one input per flight and include exact matches in the full revision check.
LEFT JOIN LATERAL (
    SELECT array_agg(l.route_id ORDER BY l.route_id) AS ids,
           string_agg(l.route_id || ':' || l.xmin::text, ',' ORDER BY l.route_id) AS revision
    FROM public.route_library l
    WHERE m.route_id IS NULL AND m.status='success'
      AND (CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END)='北京首都'
      AND l.graph_id=m.graph_id AND l.movement=m.movement
      AND l.stand_ref=m.stand_ref AND l.runway_ref=m.runway_ref
      AND l.edges_json::jsonb=m.edges_json::jsonb
) exact ON true
LEFT JOIN public.flight_enrichments e ON e.flight_pk=f.flight_pk
LEFT JOIN public.flight_surface_timings t ON t.flight_pk=f.flight_pk
LEFT JOIN public.flight_turnarounds pa ON m.movement='arrival' AND pa.arrival_flight_pk=f.flight_pk
LEFT JOIN public.flight_turnarounds pd ON m.movement='departure' AND pd.departure_flight_pk=f.flight_pk;

-- Phase 3B. Validate once under a write barrier. A fresh build without a
-- certificate uses the full check until the post-build verification runs.
CREATE TABLE IF NOT EXISTS public._reference_validity (
    graph_id text PRIMARY KEY REFERENCES public._reference_build ON DELETE CASCADE,
    valid boolean NOT NULL
);

-- C2 uses all current timing evidence, including flights without a match row.
CREATE OR REPLACE VIEW public._reference_timing_pool AS
SELECT t.graph_id,t.airport,t.flight_pk,t.movement,
       CASE WHEN t.movement='arrival' THEN f.actual_arr ELSE f.actual_dep END AS event_time,
       nullif(upper(trim(f.stand)),'') AS stand, nullif(upper(trim(f.runway)),'') AS runway,
       coalesce(t.aldt,t.atot) AS wheel,coalesce(t.runway_exit,t.runway_entry) AS boundary,
       coalesce(t.aibt,t.aobt) AS block_time,t.block_source_tier,
       coalesce(t.evidence_json->'runway_exit',t.evidence_json->'runway_entry') AS edge,
       (t.evidence_json->>'peer')::bigint AS peer,
       concat_ws('/',t.flight_pk,t.xmin,f.xmin,e.xmin) AS revision
FROM public.flight_surface_timings t
JOIN public.flights f USING (flight_pk)
JOIN public.flight_enrichments e USING (flight_pk)
WHERE e.track_role='single' AND e.graph_id=t.graph_id AND e.airport=t.airport
  AND t.source_updated_at=f.updated_at AND e.source_updated_at=f.updated_at
  AND t.movement=f.movement AND t.sample_tier<>'shared_track'
  AND t.airport=CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END;

CREATE OR REPLACE VIEW public._reference_pool_versions AS
SELECT graph_id,airport,md5(string_agg(revision,',' ORDER BY flight_pk)) AS revision
FROM public._reference_timing_pool GROUP BY graph_id,airport;

CREATE OR REPLACE VIEW public._checked_reference_graphs AS
WITH checked AS MATERIALIZED (
    SELECT i.graph_id,i.airport,count(*) AS match_count
    FROM public._reference_inputs i
    LEFT JOIN public._flight_match_quality q USING (graph_id,flight_pk)
    GROUP BY i.graph_id,i.airport
    HAVING bool_and(q.source_revision IS NOT DISTINCT FROM i.source_revision)
)
SELECT b.* FROM public._reference_build b JOIN checked USING(graph_id,airport,match_count)
WHERE NOT (b.config ? 'timing_pool_revision') OR b.config->>'timing_pool_revision' = (
    SELECT p.revision FROM public._reference_pool_versions p
    WHERE p.graph_id=b.graph_id AND p.airport=b.airport
);

CREATE OR REPLACE FUNCTION public.invalidate_reference_input() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM public._reference_validity WHERE valid) THEN RETURN NULL; END IF;
    IF TG_OP <> 'TRUNCATE' AND TG_TABLE_NAME='flight_surface_timings' THEN
        UPDATE public._reference_validity v SET valid=false
        FROM public._reference_build b
        WHERE b.graph_id=v.graph_id AND v.valid AND b.config ? 'timing_pool_revision'
          AND EXISTS (SELECT FROM affected a
                      WHERE a.graph_id=b.graph_id AND a.airport=b.airport);
    ELSIF TG_OP <> 'TRUNCATE' AND TG_TABLE_NAME IN ('flights','flight_enrichments') THEN
        UPDATE public._reference_validity v SET valid=false
        FROM public._reference_build b
        WHERE b.graph_id=v.graph_id AND v.valid AND b.config ? 'timing_pool_revision'
          AND EXISTS (SELECT FROM affected a JOIN public.flight_surface_timings t USING(flight_pk)
                      WHERE t.graph_id=b.graph_id AND t.airport=b.airport);
    END IF;
    IF TG_OP = 'TRUNCATE' THEN
        UPDATE public._reference_validity SET valid=false WHERE valid;
    ELSIF TG_TABLE_NAME IN ('flight_match_results','_flight_match_quality') THEN
        UPDATE public._reference_validity SET valid=false WHERE valid
          AND graph_id IN (SELECT graph_id FROM affected);
    ELSIF TG_TABLE_NAME = 'route_library' THEN
        UPDATE public._reference_validity v SET valid=false WHERE valid AND (
            EXISTS (SELECT FROM affected a JOIN public.flight_match_results m USING(graph_id,route_id)
                    WHERE m.graph_id=v.graph_id)
            OR EXISTS (
                SELECT FROM affected a JOIN public._flight_match_quality q USING(graph_id,route_id)
                WHERE q.graph_id=v.graph_id)
            OR EXISTS (
                -- Also invalidate pending imports when a matching path first appears.
                SELECT FROM affected a JOIN public.flight_match_results m
                  USING(graph_id,movement,stand_ref,runway_ref)
                JOIN public._reference_build b ON b.graph_id=m.graph_id
                WHERE m.graph_id=v.graph_id AND b.airport='北京首都'
                  AND m.route_id IS NULL AND m.status='success'
                  AND a.edges_json::jsonb=m.edges_json::jsonb));
    ELSIF TG_TABLE_NAME = 'flight_turnarounds' THEN
        UPDATE public._reference_validity v SET valid=false WHERE valid AND EXISTS (
            SELECT FROM affected a JOIN public._flight_match_quality q
            ON q.flight_pk IN (a.arrival_flight_pk,a.departure_flight_pk)
            WHERE q.graph_id=v.graph_id);
    ELSE
        UPDATE public._reference_validity v SET valid=false WHERE valid AND EXISTS (
            SELECT FROM affected a JOIN public._flight_match_quality q USING(flight_pk)
            WHERE q.graph_id=v.graph_id);
    END IF;
    RETURN NULL;
END $$;

DO $$
DECLARE rel text;
BEGIN
    FOREACH rel IN ARRAY ARRAY['flights','flight_match_results','route_library',
        'flight_enrichments','flight_surface_timings','flight_turnarounds','_flight_match_quality']
    LOOP
        EXECUTE format('CREATE OR REPLACE TRIGGER ref_delete_old AFTER delete ON public.%I
            REFERENCING old TABLE AS affected FOR EACH STATEMENT
            EXECUTE FUNCTION public.invalidate_reference_input()',rel);
        EXECUTE format('CREATE OR REPLACE TRIGGER ref_update_old AFTER update ON public.%I
            REFERENCING old TABLE AS affected FOR EACH STATEMENT
            EXECUTE FUNCTION public.invalidate_reference_input()',rel);
        EXECUTE format('CREATE OR REPLACE TRIGGER ref_update_new AFTER update ON public.%I
            REFERENCING new TABLE AS affected FOR EACH STATEMENT
            EXECUTE FUNCTION public.invalidate_reference_input()',rel);
        EXECUTE format('CREATE OR REPLACE TRIGGER ref_insert_new AFTER insert ON public.%I
            REFERENCING new TABLE AS affected FOR EACH STATEMENT
            EXECUTE FUNCTION public.invalidate_reference_input()',rel);
        EXECUTE format('CREATE OR REPLACE TRIGGER ref_truncate AFTER TRUNCATE ON public.%I
            FOR EACH STATEMENT EXECUTE FUNCTION public.invalidate_reference_input()',rel);
    END LOOP;
END $$;

CREATE OR REPLACE VIEW public.current_reference_graphs AS
SELECT b.* FROM public._reference_build b JOIN public._reference_validity v USING(graph_id)
WHERE v.valid
UNION ALL
SELECT c.* FROM public._checked_reference_graphs c
WHERE EXISTS (SELECT FROM public._reference_build b LEFT JOIN public._reference_validity v
              USING(graph_id) WHERE v.graph_id IS NULL)
  AND NOT EXISTS (SELECT FROM public._reference_validity v WHERE v.graph_id=c.graph_id);
CREATE OR REPLACE VIEW public.flight_match_quality AS
SELECT q.* FROM public._flight_match_quality q JOIN public.current_reference_graphs USING(graph_id);
CREATE OR REPLACE VIEW public.route_stems AS
SELECT s.* FROM public._route_stems s JOIN public.current_reference_graphs USING(graph_id);
CREATE OR REPLACE VIEW public.route_links AS
SELECT l.* FROM public._route_links l JOIN public.current_reference_graphs USING(graph_id);
CREATE OR REPLACE VIEW public.route_decompositions AS
SELECT d.* FROM public._route_decompositions d JOIN public.current_reference_graphs USING(graph_id);
CREATE OR REPLACE VIEW public.stem_reference_counts AS
SELECT d.graph_id,d.stem_id,q.movement,r.stand_ref,r.runway_ref,
       count(*) AS reference_count,
       count(*) FILTER (WHERE q.stage='trajectory') AS trajectory_count,
       count(*) FILTER (WHERE q.stage='od_bounded') AS od_bounded_count
FROM public.route_decompositions d
JOIN public._flight_match_quality q USING(graph_id,route_id)
JOIN public.route_library r USING(graph_id,route_id)
WHERE q.admitted
GROUP BY d.graph_id,d.stem_id,q.movement,r.stand_ref,r.runway_ref;

-- Phase 3A. Offline results only. Rebuilding references drops their dependent rows.
CREATE TABLE IF NOT EXISTS public._flight_route_inferences (
    graph_id text NOT NULL, movement text NOT NULL, flight_id text NOT NULL,
    stem_id text, route_id text, link_id text,
    inference_method text,
    confidence_grade text CHECK (confidence_grade IN ('high','medium','low')),
    reason_code text NOT NULL CHECK (btrim(reason_code)<>''),
    metrics_json jsonb NOT NULL CHECK (jsonb_typeof(metrics_json)='object'),
    computed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (graph_id,movement,flight_id),
    FOREIGN KEY (graph_id,movement,flight_id)
        REFERENCES public._flight_match_quality ON DELETE CASCADE,
    FOREIGN KEY (graph_id,stem_id) REFERENCES public._route_stems ON DELETE CASCADE,
    FOREIGN KEY (graph_id,route_id) REFERENCES public._route_decompositions ON DELETE CASCADE,
    CHECK (num_nonnulls(stem_id,inference_method,confidence_grade) IN (0,3)),
    CHECK (route_id IS NULL OR stem_id IS NOT NULL),
    CHECK (inference_method <> 'frequency_prior' OR (route_id IS NULL AND confidence_grade='low'))
);
-- Upgrade 3A-1's anonymous Link/Exact check without relying on auto-numbering.
DO $$
DECLARE old_check text;
BEGIN
    SELECT conname INTO old_check FROM pg_constraint
    WHERE conrelid='public._flight_route_inferences'::regclass AND contype='c'
      AND pg_get_constraintdef(oid) LIKE '%link_id IS NULL%route_id IS NOT NULL%'
      AND conname <> 'inference_output_shape';
    IF old_check IS NOT NULL THEN
        EXECUTE format('ALTER TABLE public._flight_route_inferences DROP CONSTRAINT %I', old_check);
    END IF;
END $$;
ALTER TABLE public._flight_route_inferences
    DROP CONSTRAINT IF EXISTS _flight_route_inferences_inference_method_check,
    DROP CONSTRAINT IF EXISTS inference_output_shape,
    ADD CONSTRAINT inference_output_shape CHECK (
        CASE
            WHEN inference_method IS NULL THEN route_id IS NULL AND link_id IS NULL
            WHEN inference_method='same_od_track' THEN link_id IS NULL OR route_id IS NOT NULL
            WHEN inference_method='junction_splice' THEN route_id IS NULL AND confidence_grade='low'
            WHEN inference_method IN ('adjacent_stand_track','frequency_prior','stem_recheck')
                THEN route_id IS NULL AND link_id IS NULL AND confidence_grade='low'
            ELSE false
        END
    );
CREATE INDEX IF NOT EXISTS idx_inference_stem
ON public._flight_route_inferences(graph_id,stem_id);
CREATE INDEX IF NOT EXISTS idx_inference_route
ON public._flight_route_inferences(graph_id,route_id);
CREATE OR REPLACE VIEW public.flight_route_inferences AS
SELECT i.* FROM public._flight_route_inferences i JOIN public.current_reference_graphs USING(graph_id);

-- Phase 3A release. Only the evaluated cohort, never a physical match replacement.
CREATE TABLE IF NOT EXISTS public._inference_release (
    graph_id text PRIMARY KEY REFERENCES public._reference_build ON DELETE CASCADE,
    algorithm text NOT NULL
);
CREATE OR REPLACE VIEW public.flight_route_inference_candidates AS
SELECT i.* FROM public.flight_route_inferences i JOIN public._inference_release r USING(graph_id)
WHERE i.metrics_json->>'version'=r.algorithm
  AND metrics_json->>'match_status'='success'
  AND inference_method='same_od_track' AND confidence_grade='high';
