-- =============================================================================
-- 地面观测点速度/高度过滤实验与 effective_point_count 回刷模板（PostgreSQL）
-- 说明：
--   1. 入库阶段默认不做速度/高度硬截断，保留机场边界内全部观测点。
--   2. 调参阶段请先使用第 1、2 节只读查询评估不同阈值效果（零锁表、零表膨胀）。
--   3. 确需物理清理超阈值点时，使用第 4 节事务模板；默认以 ROLLBACK 结尾，
--      验证结果满意后再手动改为 COMMIT，并在事后执行 VACUUM public.adsb_observations。
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. 速度与高度分布摸底（只读）
-- -----------------------------------------------------------------------------
SELECT
    COUNT(*) AS total_obs,
    COUNT(groundspeed) AS non_null_gs,
    ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY groundspeed)::numeric, 2) AS gs_p50_kt,
    ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY groundspeed)::numeric, 2) AS gs_p90_kt,
    ROUND(PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY groundspeed)::numeric, 2) AS gs_p95_kt,
    ROUND(PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY groundspeed)::numeric, 2) AS gs_p99_kt,
    ROUND(MAX(groundspeed)::numeric, 2) AS gs_max_kt,
    COUNT(altitude) AS non_null_alt,
    ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY altitude)::numeric, 2) AS alt_p50,
    ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY altitude)::numeric, 2) AS alt_p90,
    ROUND(PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY altitude)::numeric, 2) AS alt_p95,
    ROUND(PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY altitude)::numeric, 2) AS alt_p99,
    ROUND(MAX(altitude)::numeric, 2) AS alt_max
FROM public.adsb_observations;

-- -----------------------------------------------------------------------------
-- 2. 多组速度/高度阈值保留率对比（只读）
--    按需调整 thresholds 中的 (max_gs_kt, max_alt) 组合；NULL 表示不限制该项。
-- -----------------------------------------------------------------------------
WITH thresholds(label, max_gs_kt, max_alt) AS (
    VALUES
        ('gs<=30 (legacy)',      30.0::real,  NULL::real),
        ('gs<=60',               60.0::real,  NULL::real),
        ('gs<=80',               80.0::real,  NULL::real),
        ('gs<=100',             100.0::real,  NULL::real),
        ('gs<=80 & alt<=200',    80.0::real, 200.0::real),
        ('gs<=100 & alt<=300',  100.0::real, 300.0::real),
        ('no_filter',            NULL::real,  NULL::real)
)
SELECT
    t.label,
    COUNT(o.ts) AS kept_obs,
    COUNT(DISTINCT o.flight_pk) AS kept_flights,
    ROUND(
        COUNT(o.ts) * 100.0 / NULLIF((SELECT COUNT(*) FROM public.adsb_observations), 0),
        2
    ) AS obs_keep_pct
FROM thresholds t
LEFT JOIN public.adsb_observations o
  ON (t.max_gs_kt IS NULL OR o.groundspeed IS NULL OR o.groundspeed <= t.max_gs_kt)
 AND (t.max_alt IS NULL OR o.altitude IS NULL OR o.altitude <= t.max_alt)
GROUP BY t.label, t.max_gs_kt, t.max_alt
ORDER BY t.max_gs_kt NULLS LAST, t.max_alt NULLS LAST;

-- -----------------------------------------------------------------------------
-- 3. 存量 public.flights.effective_point_count 一次性回刷
--    口径：按不同 (longitude, latitude) 坐标去重计数。
-- -----------------------------------------------------------------------------
WITH agg AS (
    SELECT
        f.flight_pk,
        COUNT(o.ts)::INTEGER AS point_count,
        COUNT(DISTINCT (o.longitude, o.latitude)) FILTER (WHERE o.ts IS NOT NULL)::INTEGER
            AS effective_point_count
    FROM public.flights f
    LEFT JOIN public.adsb_observations o ON o.flight_pk = f.flight_pk
    GROUP BY f.flight_pk
)
UPDATE public.flights f
SET
    point_count = agg.point_count,
    effective_point_count = agg.effective_point_count,
    updated_at = now()
FROM agg
WHERE f.flight_pk = agg.flight_pk
  AND (
      f.point_count IS DISTINCT FROM agg.point_count
      OR f.effective_point_count IS DISTINCT FROM agg.effective_point_count
  );

-- -----------------------------------------------------------------------------
-- 4. 可回滚的物理过滤实验模板（默认 ROLLBACK，确认后再改 COMMIT）
--    将下方参数 max_gs_kt / max_alt 替换为目标阈值；NULL 表示不限制。
-- -----------------------------------------------------------------------------
BEGIN;

CREATE TEMP TABLE _affected_flights (
    flight_pk BIGINT PRIMARY KEY
) ON COMMIT DROP;

WITH params AS (
    SELECT
        80.0::real AS max_gs_kt,
        NULL::real AS max_alt
),
deleted AS (
    DELETE FROM public.adsb_observations o
    USING params p
    WHERE (p.max_gs_kt IS NOT NULL AND o.groundspeed IS NOT NULL AND o.groundspeed > p.max_gs_kt)
       OR (p.max_alt IS NOT NULL AND o.altitude IS NOT NULL AND o.altitude > p.max_alt)
    RETURNING o.flight_pk
)
INSERT INTO _affected_flights (flight_pk)
SELECT DISTINCT flight_pk
FROM deleted;

-- 独立语句重新聚合（新语句快照严格可见已删除结果）
WITH agg AS (
    SELECT
        a.flight_pk,
        MIN(o.ts) AS start_time,
        MAX(o.ts) AS end_time,
        COUNT(o.ts)::INTEGER AS point_count,
        COUNT(DISTINCT (o.longitude, o.latitude)) FILTER (WHERE o.ts IS NOT NULL)::INTEGER
            AS effective_point_count
    FROM _affected_flights a
    LEFT JOIN public.adsb_observations o ON o.flight_pk = a.flight_pk
    GROUP BY a.flight_pk
)
UPDATE public.flights f
SET
    start_time = agg.start_time,
    end_time = agg.end_time,
    point_count = agg.point_count,
    effective_point_count = agg.effective_point_count,
    updated_at = now()
FROM agg
WHERE f.flight_pk = agg.flight_pk;

-- 检查过滤后的汇总分布（同一事务内可见）
SELECT
    movement,
    COUNT(*) AS total_flights,
    COUNT(*) FILTER (WHERE point_count = 0) AS empty_flights,
    COUNT(*) FILTER (WHERE effective_point_count <= 1) AS static_or_single_point_flights,
    SUM(point_count) AS remaining_obs
FROM public.flights
GROUP BY movement
ORDER BY movement;

-- 确认无误后手动将 ROLLBACK 改为 COMMIT；大批量删除提交后建议执行 VACUUM ANALYZE public.adsb_observations;
ROLLBACK;
