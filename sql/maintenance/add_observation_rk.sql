-- =============================================================================
-- 在线迁移：为 public.adsb_observations 增加逻辑点排序列 rk
--
-- 说明：
--   1. 不需要重导数据，可直接在现有库上执行（安全幂等：仅回填 rk IS NULL 的未删除点，
--      重复执行不会覆盖迁移后人工调整过的 rk）。
--   2. 仅对未删除点 (NOT deleted) 计算 rk；历史已删除点保持 rk IS NULL。
--   3. 同一航班内相同 (longitude, latitude) 视为一个逻辑点，共享同一个 rk，
--      按该坐标首次出现的 (ts, observation_id) 顺序以步长 1024 递增（0, 1024, 2048, ...）。
--   4. 用部分索引 (flight_pk, rk, observation_id) WHERE NOT deleted 替换原 (flight_pk, ts) 索引。
-- =============================================================================

BEGIN;

ALTER TABLE public.adsb_observations
    ADD COLUMN IF NOT EXISTS rk BIGINT;

WITH target_flights AS (
    SELECT DISTINCT flight_pk
    FROM public.adsb_observations
    WHERE NOT deleted
      AND rk IS NULL
),
first_seen AS (
    SELECT DISTINCT ON (o.flight_pk, o.longitude, o.latitude)
        o.flight_pk,
        o.longitude,
        o.latitude,
        o.ts AS first_ts,
        o.observation_id AS first_obs_id
    FROM public.adsb_observations o
    JOIN target_flights tf ON tf.flight_pk = o.flight_pk
    WHERE NOT o.deleted
    ORDER BY o.flight_pk, o.longitude, o.latitude, o.ts, o.observation_id
),
ranked_coords AS (
    SELECT
        flight_pk,
        longitude,
        latitude,
        (
            ROW_NUMBER() OVER (
                PARTITION BY flight_pk
                ORDER BY first_ts, first_obs_id
            ) - 1
        ) * 1024 AS rk
    FROM first_seen
)
UPDATE public.adsb_observations o
SET rk = r.rk
FROM ranked_coords r
WHERE o.flight_pk = r.flight_pk
  AND o.longitude = r.longitude
  AND o.latitude = r.latitude
  AND NOT o.deleted
  AND o.rk IS NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_adsb_observations_rk_not_null'
          AND conrelid = 'public.adsb_observations'::regclass
    ) THEN
        ALTER TABLE public.adsb_observations
            ADD CONSTRAINT chk_adsb_observations_rk_not_null
            CHECK (deleted OR rk IS NOT NULL);
    END IF;
END $$;

DROP INDEX IF EXISTS public.idx_adsb_observations_flight_ts;

CREATE INDEX IF NOT EXISTS idx_adsb_observations_flight_rk
ON public.adsb_observations (flight_pk, rk, observation_id)
WHERE NOT deleted;

COMMIT;

-- 大表回填完成后建议执行：
VACUUM ANALYZE public.adsb_observations;
