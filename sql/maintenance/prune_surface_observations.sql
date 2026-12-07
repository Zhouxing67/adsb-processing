-- -----------------------------------------------------------------------------
-- 全库清理超阈值观测及有效点少于 6 个的航班，默认提交。
--    将下方参数 max_gs_kt / max_alt 替换为目标阈值；NULL 表示不限制。
-- -----------------------------------------------------------------------------
BEGIN;
CREATE TEMP TABLE _affected_flights (
    flight_pk BIGINT PRIMARY KEY
) ON COMMIT DROP;

WITH params AS (
    SELECT
        40.0::real AS max_gs_kt,
        0::real AS max_alt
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

-- 删除有效点低于6的航班。
DELETE FROM public.adsb_observations ao
WHERE EXISTS (
    SELECT 1
    FROM public.flights fl
    WHERE fl.flight_pk = ao.flight_pk
      AND fl.effective_point_count < 6
);
DELETE from public.flights WHERE effective_point_count < 6;

-- 大批量删除提交后建议执行 VACUUM ANALYZE public.adsb_observations;
COMMIT ;
