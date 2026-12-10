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
    flight_pk          BIGSERIAL PRIMARY KEY,
    movement           TEXT NOT NULL CHECK (movement IN ('arrival', 'departure')),
    flight_id          TEXT NOT NULL,
    number             TEXT,
    a_num              TEXT,
    r_type             TEXT,
    org_name           TEXT,
    dst_name           TEXT,
    org_runway         TEXT,
    dst_runway         TEXT,
    stand              TEXT,
    sche_dep           TIMESTAMPTZ,
    sche_arr           TIMESTAMPTZ,
    actual_dep         TIMESTAMPTZ,
    actual_arr         TIMESTAMPTZ,
    start_time         TIMESTAMPTZ,
    end_time           TIMESTAMPTZ,
    point_count           INTEGER NOT NULL DEFAULT 0,
    effective_point_count INTEGER NOT NULL DEFAULT 0,
    number_count          INTEGER NOT NULL DEFAULT 0,
    stand_count        INTEGER NOT NULL DEFAULT 0,
    conflict_fields    JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_month       TEXT,
    stand_updated_at   TIMESTAMPTZ,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (movement, flight_id)
);

CREATE INDEX IF NOT EXISTS idx_flights_movement_number
ON public.flights (movement, number)
WHERE number IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_a_num
ON public.flights (a_num)
WHERE a_num IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_start_time
ON public.flights (start_time);

CREATE INDEX IF NOT EXISTS idx_flights_actual_dep
ON public.flights (actual_dep)
WHERE actual_dep IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_actual_arr
ON public.flights (actual_arr)
WHERE actual_arr IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_point_count
ON public.flights (point_count)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_movement_start_time
ON public.flights (movement, start_time)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_effective_point_count
ON public.flights (effective_point_count)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_flights_stand
ON public.flights (stand)
WHERE start_time IS NOT NULL AND end_time IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.adsb_observations (
    observation_id BIGSERIAL PRIMARY KEY,
    flight_pk     BIGINT NOT NULL,
    ts            TIMESTAMPTZ NOT NULL,
    longitude     DOUBLE PRECISION NOT NULL,
    latitude      DOUBLE PRECISION NOT NULL,
    altitude      REAL,
    groundspeed   REAL,
    vertical_rate REAL,
    track         REAL,
    source_month  TEXT
);

-- Also upgrades existing installations; IDs remain internal record identities.
ALTER TABLE public.adsb_observations ADD COLUMN IF NOT EXISTS observation_id BIGSERIAL;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.adsb_observations'::regclass AND contype = 'p'
    ) THEN
        ALTER TABLE public.adsb_observations ADD PRIMARY KEY (observation_id);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_adsb_observations_flight_ts
ON public.adsb_observations (flight_pk, ts);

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

CREATE TABLE IF NOT EXISTS public.match_issues (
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

CREATE INDEX IF NOT EXISTS idx_route_library_od
ON public.route_library (graph_id, movement, stand_ref, runway_ref);

CREATE INDEX IF NOT EXISTS idx_route_library_graph_status
ON public.route_library (graph_id, status);

CREATE TABLE IF NOT EXISTS public.flight_match_results (
    graph_id          TEXT NOT NULL,
    movement          TEXT NOT NULL CHECK (movement IN ('arrival', 'departure')),
    flight_id         TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('success', 'failed')),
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
    source            TEXT NOT NULL DEFAULT 'batch',
    config_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
    match_source      TEXT,
    coverage_ratio    DOUBLE PRECISION,
    max_gap_m         DOUBLE PRECISION,
    route_id          TEXT REFERENCES public.route_library(route_id) ON DELETE SET NULL,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (graph_id, movement, flight_id)
);

ALTER TABLE public.flight_match_results ADD COLUMN IF NOT EXISTS diagnostics JSONB;

CREATE INDEX IF NOT EXISTS idx_flight_match_results_diagnostics
ON public.flight_match_results USING gin (diagnostics jsonb_path_ops)
WHERE diagnostics @> '{"phase1_result":"label_conflict"}'::jsonb;

CREATE INDEX IF NOT EXISTS idx_flight_match_results_graph_status
ON public.flight_match_results (graph_id, status, failure_type);

CREATE INDEX IF NOT EXISTS idx_flight_match_results_graph_od
ON public.flight_match_results (graph_id, movement, stand_ref, runway_ref);

CREATE INDEX IF NOT EXISTS idx_flight_match_results_route
ON public.flight_match_results (route_id)
WHERE route_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.airports_od (
    odid BIGSERIAL PRIMARY KEY,
    ref  TEXT NOT NULL CONSTRAINT chk_airports_od_ref_not_blank CHECK (btrim(ref) <> ''),
    type TEXT NOT NULL CHECK (type IN ('stand', 'runway')),
    UNIQUE (type, ref)
);

-- Audit decisions for directly applied OD completion.
ALTER TABLE public.flights ADD COLUMN IF NOT EXISTS od_review JSONB;

CREATE INDEX IF NOT EXISTS idx_flights_od_review
ON public.flights (flight_pk) WHERE od_review IS NOT NULL;
