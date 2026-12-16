-- 地速与高度分布、阈值保留率（只读）。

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
FROM public.adsb_observations
WHERE NOT deleted;

-- -----------------------------------------------------------------------------
-- 2. 多组速度/高度阈值保留率对比（只读）
--    按需调整 thresholds 中的 (max_gs_kt, max_alt) 组合；NULL 表示不限制该项。
-- -----------------------------------------------------------------------------
WITH thresholds(label, max_gs_kt, max_alt) AS (
    VALUES
        ('gs<=30 (legacy) & alt <= 0',      30.0::real,  0::real),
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
        COUNT(o.ts) * 100.0
        / NULLIF((SELECT COUNT(*) FROM public.adsb_observations WHERE NOT deleted), 0),
        2
    ) AS obs_keep_pct
FROM thresholds t
LEFT JOIN public.adsb_observations o
  ON NOT o.deleted
 AND (t.max_gs_kt IS NULL OR o.groundspeed IS NULL OR o.groundspeed <= t.max_gs_kt)
 AND (t.max_alt IS NULL OR o.altitude IS NULL OR o.altitude <= t.max_alt)
GROUP BY t.label, t.max_gs_kt, t.max_alt
ORDER BY t.max_gs_kt NULLS LAST, t.max_alt NULLS LAST;
