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
        30.0::real AS max_gs_kt,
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

-- 收集有效点低于 6 的待删航班，以及所有需要失效旧匹配结果的受影响航班。
CREATE TEMP TABLE _deleted_flights ON COMMIT DROP AS
SELECT flight_pk, movement, flight_id
FROM public.flights
WHERE effective_point_count < 6;

CREATE TEMP TABLE _stale_match_flights ON COMMIT DROP AS
SELECT f.movement, f.flight_id
FROM _affected_flights a
JOIN public.flights f ON f.flight_pk = a.flight_pk
UNION
SELECT movement, flight_id
FROM _deleted_flights;

-- 失效所有轨迹变化或待删航班在各图下的旧匹配结果。
DELETE FROM public.flight_match_results r
USING _stale_match_flights s
WHERE r.movement = s.movement
  AND r.flight_id = s.flight_id;

-- 对整班删除的航班清理异常记录、残留观测和航班主表记录。
DELETE FROM public.match_issues i
USING _deleted_flights d
WHERE i.movement = d.movement
  AND i.flight_id = d.flight_id;

DELETE FROM public.adsb_observations ao
USING _deleted_flights d
WHERE ao.flight_pk = d.flight_pk;

DELETE FROM public.flights f
USING _deleted_flights d
WHERE f.flight_pk = d.flight_pk;

-- 大批量删除提交后建议执行 VACUUM ANALYZE public.adsb_observations;
COMMIT;
