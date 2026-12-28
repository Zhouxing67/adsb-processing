-- -----------------------------------------------------------------------------
-- 全库软删除超阈值观测，并对剩余有效点少于 6 个的航班软删除全部残留观测，默认提交。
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
soft_deleted AS (
    UPDATE public.adsb_observations o
    SET deleted = TRUE
    FROM params p
    WHERE NOT o.deleted
      AND (
          (p.max_gs_kt IS NOT NULL AND o.groundspeed IS NOT NULL AND o.groundspeed > p.max_gs_kt)
          OR (p.max_alt IS NOT NULL AND o.altitude IS NOT NULL AND o.altitude > p.max_alt)
      )
    RETURNING o.flight_pk
)
INSERT INTO _affected_flights (flight_pk)
SELECT DISTINCT flight_pk
FROM soft_deleted;

-- 独立语句按未软删观测重新聚合受影响航班汇总。
WITH agg AS (
    SELECT
        a.flight_pk,
        MIN(o.ts) AS start_time,
        MAX(o.ts) AS end_time,
        COUNT(o.ts)::INTEGER AS point_count,
        COUNT(DISTINCT (o.longitude, o.latitude)) FILTER (WHERE o.ts IS NOT NULL)::INTEGER
            AS effective_point_count
    FROM _affected_flights a
    LEFT JOIN public.adsb_observations o
      ON o.flight_pk = a.flight_pk
     AND NOT o.deleted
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

-- 收集剩余有效点低于 6 的航班，软删除其残留观测并清零汇总。
CREATE TEMP TABLE _pruned_flights ON COMMIT DROP AS
SELECT flight_pk, movement, flight_id
FROM public.flights
WHERE effective_point_count < 6
  AND point_count > 0;

UPDATE public.adsb_observations o
SET deleted = TRUE
FROM _pruned_flights p
WHERE o.flight_pk = p.flight_pk
  AND NOT o.deleted;

UPDATE public.flights f
SET
    start_time = NULL,
    end_time = NULL,
    point_count = 0,
    effective_point_count = 0,
    updated_at = now()
FROM _pruned_flights p
WHERE f.flight_pk = p.flight_pk;

-- 失效所有轨迹变化航班在各图下的旧匹配结果。
CREATE TEMP TABLE _stale_match_flights ON COMMIT DROP AS
SELECT f.movement, f.flight_id
FROM _affected_flights a
JOIN public.flights f ON f.flight_pk = a.flight_pk
UNION
SELECT movement, flight_id
FROM _pruned_flights;

WITH deleted_matches AS (
    DELETE FROM public.flight_match_results r
    USING _stale_match_flights s
    WHERE r.movement = s.movement
      AND r.flight_id = s.flight_id
    RETURNING r.route_id
),
decrements AS (
    SELECT route_id, COUNT(*)::INTEGER AS delta
    FROM deleted_matches
    WHERE route_id IS NOT NULL
    GROUP BY route_id
),
updated_routes AS (
    UPDATE public.route_library rl
    SET support_count = rl.support_count - d.delta
    FROM decrements d
    WHERE rl.route_id = d.route_id
    RETURNING rl.route_id, rl.support_count
)
DELETE FROM public.route_library rl
USING updated_routes u
WHERE rl.route_id = u.route_id
  AND u.support_count <= 0;

-- 大批量更新提交后建议执行 VACUUM ANALYZE public.adsb_observations;
COMMIT;
