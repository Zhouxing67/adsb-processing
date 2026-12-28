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
    support_count         INTEGER NOT NULL DEFAULT 0 CHECK (support_count >= 0),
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
    observation_count INTEGER,
    elapsed_seconds   DOUBLE PRECISION NOT NULL DEFAULT 0,
    config_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
    coverage_ratio    DOUBLE PRECISION,
    max_gap_m         DOUBLE PRECISION,
    route_id          TEXT REFERENCES public.route_library(route_id) ON DELETE RESTRICT,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (graph_id, movement, flight_id),
    CHECK ((status = 'success') = (route_id IS NOT NULL))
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

-- ---------------------------------------------------------------------------
-- Core airport expression index for batch enrichment queries
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_flights_airport_pk
ON public.flights ((CASE WHEN movement = 'arrival' THEN dst_name ELSE org_name END), flight_pk);

-- ---------------------------------------------------------------------------
-- Surface enrichment derived tables (7 direct-read tables, 0 views, 0 triggers)
-- Recomputable per airport / graph_id; never overwrites raw facts or reviews.
-- ---------------------------------------------------------------------------

-- Per-graph build metadata, release flag, and application-managed staleness.
CREATE TABLE IF NOT EXISTS public.surface_builds (
    graph_id TEXT PRIMARY KEY,
    airport TEXT NOT NULL,
    reference_algorithm TEXT,
    reference_config JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(reference_config) = 'object'),
    match_count INTEGER NOT NULL DEFAULT 0,
    reference_built_at TIMESTAMPTZ,
    inference_algorithm TEXT,
    inference_released BOOLEAN NOT NULL DEFAULT false,
    inference_built_at TIMESTAMPTZ,
    stale BOOLEAN NOT NULL DEFAULT false,
    stale_reason TEXT,
    stale_at TIMESTAMPTZ
);

-- Flight-level 1:1 derived profile: screening/shared-track/OD candidates + six-event timings.
CREATE TABLE IF NOT EXISTS public.flight_surface_profiles (
    flight_pk BIGINT PRIMARY KEY REFERENCES public.flights(flight_pk) ON DELETE CASCADE,
    airport TEXT NOT NULL,
    movement TEXT NOT NULL CHECK (movement IN ('arrival', 'departure')),
    screening_graph_id TEXT,
    screening_updated_at TIMESTAMPTZ,
    track_role TEXT CHECK (track_role IN ('single', 'primary', 'secondary', 'unresolved')),
    shared_with_flight_pk BIGINT REFERENCES public.flights(flight_pk) ON DELETE CASCADE,
    unpaired_reason TEXT,
    stand_candidate TEXT,
    stand_source TEXT,
    screening_evidence JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(screening_evidence) = 'object'),
    screening_computed_at TIMESTAMPTZ,
    timing_graph_id TEXT,
    timing_updated_at TIMESTAMPTZ,
    aldt TIMESTAMPTZ,
    runway_exit TIMESTAMPTZ,
    aibt TIMESTAMPTZ,
    aobt TIMESTAMPTZ,
    runway_entry TIMESTAMPTZ,
    atot TIMESTAMPTZ,
    runway_occupancy_s DOUBLE PRECISION CHECK (runway_occupancy_s >= 0),
    taxi_in_s DOUBLE PRECISION CHECK (taxi_in_s >= 0),
    taxi_out_s DOUBLE PRECISION CHECK (taxi_out_s >= 0),
    surface_taxi_s DOUBLE PRECISION CHECK (surface_taxi_s >= 0),
    block_source_tier TEXT CHECK (block_source_tier IN
        ('reported', 'track_observed', 'track_extrapolated', 'model_estimated', 'missing')),
    sample_tier TEXT CHECK (sample_tier IN
        ('priority', 'estimated', 'turnaround_check', 'block_check', 'missing_duration', 'shared_track')),
    uses_post_hoc_track BOOLEAN,
    uses_paired_turnaround BOOLEAN,
    timing_evidence JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(timing_evidence) = 'object'),
    timing_computed_at TIMESTAMPTZ,
    CHECK (track_role IS NULL OR (screening_graph_id IS NOT NULL AND screening_updated_at IS NOT NULL)),
    CHECK (track_role IS NULL OR ((track_role = 'single') = (shared_with_flight_pk IS NULL))),
    CHECK (flight_pk <> shared_with_flight_pk),
    CHECK ((stand_candidate IS NULL) = (stand_source IS NULL)),
    CHECK (stand_candidate IS NULL OR (track_role = 'single' AND unpaired_reason IS NULL)),
    CHECK (sample_tier IS NULL OR (
        timing_graph_id IS NOT NULL AND timing_updated_at IS NOT NULL
        AND block_source_tier IS NOT NULL
        AND uses_post_hoc_track IS NOT NULL AND uses_paired_turnaround IS NOT NULL
    )),
    CHECK (CASE WHEN movement = 'arrival'
        THEN num_nonnulls(aobt, runway_entry, atot, taxi_out_s) = 0
        ELSE num_nonnulls(aldt, runway_exit, aibt, taxi_in_s) = 0 END)
);

CREATE INDEX IF NOT EXISTS idx_surface_profiles_airport
ON public.flight_surface_profiles (airport);

CREATE INDEX IF NOT EXISTS idx_surface_profiles_airport_tier
ON public.flight_surface_profiles (airport, sample_tier);

CREATE INDEX IF NOT EXISTS idx_surface_profiles_timing_pool
ON public.flight_surface_profiles (timing_graph_id, airport)
WHERE sample_tier IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_surface_profiles_peer
ON public.flight_surface_profiles (shared_with_flight_pk)
WHERE shared_with_flight_pk IS NOT NULL;

-- Strict 1:1 reciprocal arrival-departure turnaround pairing.
CREATE TABLE IF NOT EXISTS public.flight_turnarounds (
    arrival_flight_pk BIGINT PRIMARY KEY
        REFERENCES public.flight_surface_profiles(flight_pk) ON DELETE CASCADE,
    departure_flight_pk BIGINT NOT NULL UNIQUE
        REFERENCES public.flight_surface_profiles(flight_pk) ON DELETE CASCADE,
    event_gap_min DOUBLE PRECISION NOT NULL CHECK (event_gap_min > 0),
    dwell_min DOUBLE PRECISION CHECK (dwell_min >= 0),
    tow_status TEXT NOT NULL CHECK (tow_status IN
        ('same_stand', 'suspected_tow', 'mismatch_unconfirmed', 'insufficient')),
    tow_confidence TEXT CHECK (tow_confidence IN ('high', 'medium', 'low')),
    reason TEXT NOT NULL,
    CHECK (arrival_flight_pk <> departure_flight_pk),
    CHECK ((tow_status = 'suspected_tow') = (tow_confidence IS NOT NULL))
);

-- Graph-scoped reference route skeleton: stems, shared links, and exact decompositions.
CREATE TABLE IF NOT EXISTS public.route_stems (
    graph_id TEXT NOT NULL REFERENCES public.surface_builds(graph_id) ON DELETE CASCADE,
    stem_id TEXT NOT NULL,
    movement TEXT NOT NULL,
    runway_ref TEXT NOT NULL,
    apron_group TEXT,
    edges_json TEXT NOT NULL,
    PRIMARY KEY (graph_id, stem_id)
);

CREATE TABLE IF NOT EXISTS public.route_links (
    graph_id TEXT NOT NULL REFERENCES public.surface_builds(graph_id) ON DELETE CASCADE,
    link_id TEXT NOT NULL,
    movement TEXT NOT NULL,
    stand_ref TEXT NOT NULL,
    runway_ref TEXT NOT NULL,
    apron_group TEXT,
    edges_json TEXT NOT NULL,
    PRIMARY KEY (graph_id, link_id)
);

CREATE TABLE IF NOT EXISTS public.route_decompositions (
    graph_id TEXT NOT NULL REFERENCES public.surface_builds(graph_id) ON DELETE CASCADE,
    route_id TEXT NOT NULL,
    stem_id TEXT NOT NULL,
    link_id TEXT,
    junction_node TEXT,
    reference_count INTEGER NOT NULL CHECK (reference_count > 0),
    PRIMARY KEY (graph_id, route_id),
    FOREIGN KEY (graph_id, stem_id) REFERENCES public.route_stems,
    FOREIGN KEY (graph_id, link_id) REFERENCES public.route_links,
    CHECK (link_id IS NULL OR junction_node IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_decompositions_stem
ON public.route_decompositions (graph_id, stem_id);

CREATE INDEX IF NOT EXISTS idx_decompositions_link
ON public.route_decompositions (graph_id, link_id);

-- Graph-scoped per-flight reference admission (C2) and mutually exclusive offline inference (C3).
CREATE TABLE IF NOT EXISTS public.flight_surface_routes (
    graph_id TEXT NOT NULL REFERENCES public.surface_builds(graph_id) ON DELETE CASCADE,
    movement TEXT NOT NULL,
    flight_id TEXT NOT NULL,
    flight_pk BIGINT NOT NULL,
    source_month TEXT NOT NULL,
    stage TEXT NOT NULL,
    physical_route_id TEXT,
    admitted BOOLEAN NOT NULL,
    reject_reasons TEXT[] NOT NULL,
    quality_metrics JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(quality_metrics) = 'object'),
    inferred_stem_id TEXT,
    inferred_route_id TEXT,
    inferred_link_id TEXT,
    inference_method TEXT,
    confidence_grade TEXT CHECK (confidence_grade IN ('high', 'medium', 'low')),
    inference_reason TEXT CHECK (inference_reason IS NULL OR btrim(inference_reason) <> ''),
    inference_metrics JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(inference_metrics) = 'object'),
    is_released_candidate BOOLEAN NOT NULL DEFAULT false,
    inference_computed_at TIMESTAMPTZ,
    PRIMARY KEY (graph_id, movement, flight_id),
    UNIQUE (graph_id, flight_pk),
    FOREIGN KEY (graph_id, inferred_stem_id) REFERENCES public.route_stems ON DELETE CASCADE,
    FOREIGN KEY (graph_id, inferred_route_id) REFERENCES public.route_decompositions ON DELETE CASCADE,
    CHECK (admitted = (cardinality(reject_reasons) = 0)),
    CHECK (NOT admitted OR (physical_route_id IS NOT NULL AND stage IN ('trajectory', 'od_bounded'))),
    CHECK (NOT (admitted AND (inference_method IS NOT NULL OR inference_reason IS NOT NULL))),
    CHECK (num_nonnulls(inferred_stem_id, inference_method, confidence_grade) IN (0, 3)),
    CHECK (inferred_route_id IS NULL OR inferred_stem_id IS NOT NULL),
    CHECK (inference_method IS NULL OR inference_reason IS NOT NULL),
    CHECK (NOT is_released_candidate OR (
        inference_method = 'same_od_track' AND confidence_grade = 'high'
    )),
    CONSTRAINT inference_output_shape CHECK (
        CASE
            WHEN inference_method IS NULL THEN inferred_route_id IS NULL AND inferred_link_id IS NULL
            WHEN inference_method = 'same_od_track'
                THEN inferred_link_id IS NULL OR inferred_route_id IS NOT NULL
            WHEN inference_method = 'junction_splice'
                THEN inferred_route_id IS NULL AND confidence_grade = 'low'
            WHEN inference_method IN ('adjacent_stand_track', 'frequency_prior', 'stem_recheck')
                THEN inferred_route_id IS NULL AND inferred_link_id IS NULL AND confidence_grade = 'low'
            ELSE false
        END
    )
);

CREATE INDEX IF NOT EXISTS idx_surface_routes_admitted
ON public.flight_surface_routes (graph_id, physical_route_id)
WHERE admitted;

CREATE INDEX IF NOT EXISTS idx_surface_routes_inferred_stem
ON public.flight_surface_routes (graph_id, inferred_stem_id)
WHERE inferred_stem_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_surface_routes_inferred_route
ON public.flight_surface_routes (graph_id, inferred_route_id)
WHERE inferred_route_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_surface_routes_released
ON public.flight_surface_routes (graph_id)
WHERE is_released_candidate;
