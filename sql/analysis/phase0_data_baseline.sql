-- =============================================================================
-- 阶段 0：当前 PostgreSQL 数据只读基线分析 SQL 集
-- 适用数据库：adsb_local（PostgreSQL，只读执行，不修改任何表数据或结构）
-- 建议执行方式：
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 \
--     -c "SET default_transaction_read_only = on;" \
--     -f sql/analysis/phase0_data_baseline.sql
--
-- 说明：
--   1. 所有查询均为只读 SELECT，严格区分统计分母（全量航班 / 有效轨迹航班 / 已匹配航班 / 观测步长）。
--   2. 涉及时序间隔与跳变时，统一按 (ts, observation_id) 排序（而非逻辑点排序列 rk）。
--   3. 涉及六时刻轨迹片段完整性时，显式区分未软删有效观测 (NOT deleted) 与全量观测 (含 deleted = TRUE)。
-- =============================================================================

SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY;

-- -----------------------------------------------------------------------------
-- 0. 库级盘点与入库台账
-- -----------------------------------------------------------------------------
SELECT
    current_database() AS database_name,
    current_setting('TimeZone') AS session_timezone,
    current_setting('transaction_read_only') AS read_only_mode;

SELECT source_month, source_file, imported_at, arr_rows, arr_flights, dep_rows, dep_flights, note
FROM public.ingest_batches
ORDER BY source_month;

-- -----------------------------------------------------------------------------
-- 1. 各月、进离港航班数量及轨迹覆盖情况（分母：public.flights 全量）
-- -----------------------------------------------------------------------------
SELECT
    COALESCE(source_month, 'ALL') AS source_month,
    COALESCE(movement, 'ALL') AS movement,
    COUNT(*) AS total_flights,
    COUNT(*) FILTER (WHERE point_count > 0) AS has_active_track,
    ROUND(100.0 * COUNT(*) FILTER (WHERE point_count > 0) / COUNT(*), 2) AS pct_active_track,
    COUNT(*) FILTER (WHERE effective_point_count >= 10) AS eff_ge_10,
    SUM(point_count) AS sum_active_obs,
    SUM(effective_point_count) AS sum_eff_pts,
    ROUND(AVG(effective_point_count)::numeric, 2) AS avg_eff_pts_all,
    PERCENTILE_DISC(0.5) WITHIN GROUP (ORDER BY effective_point_count)
        FILTER (WHERE effective_point_count > 0) AS p50_eff_pts_active,
    MIN(start_time) AS min_start_time,
    MAX(end_time) AS max_end_time
FROM public.flights
GROUP BY ROLLUP(source_month, movement)
ORDER BY source_month NULLS LAST, movement NULLS LAST;

-- 1b. 各月无有效轨迹原因拆解：原始无低速点 vs 低速点不足 6 个被软删裁剪
WITH per_flight AS (
    SELECT
        flight_pk,
        COUNT(*) AS all_pts,
        COUNT(*) FILTER (WHERE NOT deleted) AS act_pts,
        COUNT(*) FILTER (WHERE deleted AND groundspeed <= 30) AS del_low_gs_pts,
        COUNT(*) FILTER (WHERE groundspeed >= 60) AS all_gs60_pts
    FROM public.adsb_observations
    GROUP BY flight_pk
)
SELECT
    f.source_month,
    f.movement,
    COUNT(*) AS total_flights,
    COUNT(*) FILTER (WHERE p.act_pts > 0) AS has_active_track,
    COUNT(*) FILTER (WHERE p.act_pts = 0 AND p.del_low_gs_pts > 0) AS pruned_low_gs_lt6,
    COUNT(*) FILTER (WHERE p.act_pts = 0 AND p.del_low_gs_pts = 0) AS zero_low_gs_raw,
    COUNT(*) FILTER (WHERE p.all_gs60_pts >= 1) AS has_all_gs60,
    ROUND(AVG(p.all_pts)::numeric, 1) AS avg_all_pts
FROM public.flights f
JOIN per_flight p ON p.flight_pk = f.flight_pk
GROUP BY f.source_month, f.movement
ORDER BY f.source_month, f.movement;

-- -----------------------------------------------------------------------------
-- 2. 注册号、机位、跑道和时间字段缺失率（空值或纯空白均计为缺失）
-- -----------------------------------------------------------------------------
SELECT
    COALESCE(movement, 'ALL') AS movement,
    COUNT(*) AS total_flights,
    COUNT(*) FILTER (WHERE NULLIF(btrim(a_num), '') IS NULL) AS miss_a_num,
    COUNT(*) FILTER (WHERE NULLIF(btrim(stand), '') IS NULL) AS miss_stand,
    ROUND(100.0 * COUNT(*) FILTER (WHERE NULLIF(btrim(stand), '') IS NULL) / COUNT(*), 2) AS pct_miss_stand,
    COUNT(*) FILTER (WHERE NULLIF(btrim(runway), '') IS NULL) AS miss_runway,
    ROUND(100.0 * COUNT(*) FILTER (WHERE NULLIF(btrim(runway), '') IS NULL) / COUNT(*), 2) AS pct_miss_runway,
    COUNT(*) FILTER (WHERE sche_dep IS NULL) AS miss_sche_dep,
    COUNT(*) FILTER (WHERE sche_arr IS NULL) AS miss_sche_arr,
    COUNT(*) FILTER (WHERE actual_dep IS NULL) AS miss_actual_dep,
    COUNT(*) FILTER (WHERE actual_arr IS NULL) AS miss_actual_arr,
    COUNT(*) FILTER (WHERE start_time IS NULL OR end_time IS NULL) AS miss_track_bounds,
    COUNT(*) FILTER (WHERE conflict_fields <> '{}'::jsonb) AS has_conflict_fields,
    COUNT(*) FILTER (WHERE od_review IS NOT NULL) AS has_od_review
FROM public.flights
GROUP BY ROLLUP(movement)
ORDER BY movement NULLS LAST;

SELECT
    source_month,
    movement,
    COUNT(*) AS total_flights,
    ROUND(100.0 * COUNT(*) FILTER (WHERE NULLIF(btrim(a_num), '') IS NULL) / COUNT(*), 2) AS pct_miss_a_num,
    ROUND(100.0 * COUNT(*) FILTER (WHERE NULLIF(btrim(stand), '') IS NULL) / COUNT(*), 2) AS pct_miss_stand,
    ROUND(100.0 * COUNT(*) FILTER (WHERE NULLIF(btrim(runway), '') IS NULL) / COUNT(*), 2) AS pct_miss_runway,
    ROUND(100.0 * COUNT(*) FILTER (WHERE start_time IS NULL OR end_time IS NULL) / COUNT(*), 2) AS pct_miss_track_bounds
FROM public.flights
GROUP BY source_month, movement
ORDER BY source_month, movement;

-- -----------------------------------------------------------------------------
-- 3. actual_arr / actual_dep 精度与业务语义核验
-- -----------------------------------------------------------------------------
-- 3a. 秒级精度核验（是否整分截断）与 source_month 归属口径
SELECT
    movement,
    COUNT(*) AS total_flights,
    COUNT(*) FILTER (WHERE actual_arr IS NOT NULL AND EXTRACT(SECOND FROM actual_arr) = 0) AS act_arr_sec0,
    COUNT(*) FILTER (WHERE actual_dep IS NOT NULL AND EXTRACT(SECOND FROM actual_dep) = 0) AS act_dep_sec0,
    COUNT(*) FILTER (WHERE TO_CHAR(actual_arr AT TIME ZONE 'Asia/Shanghai', 'YYYY-MM') <> source_month) AS act_arr_ne_src_month,
    COUNT(*) FILTER (WHERE TO_CHAR(actual_dep AT TIME ZONE 'Asia/Shanghai', 'YYYY-MM') <> source_month) AS act_dep_ne_src_month,
    COUNT(*) FILTER (WHERE TO_CHAR(sche_dep AT TIME ZONE 'Asia/Shanghai', 'YYYY-MM') <> source_month) AS sche_dep_ne_src_month
FROM public.flights
GROUP BY movement
ORDER BY movement;

-- 3b. actual_arr / actual_dep 与有效轨迹起止时刻 [start_time, end_time] 的相对时差（秒）
WITH base AS (
    SELECT
        movement,
        CASE WHEN movement = 'arrival' THEN actual_arr ELSE actual_dep END AS act_ts,
        start_time,
        end_time
    FROM public.flights
    WHERE start_time IS NOT NULL
      AND end_time IS NOT NULL
      AND (CASE WHEN movement = 'arrival' THEN actual_arr ELSE actual_dep END) IS NOT NULL
)
SELECT
    movement,
    COUNT(*) AS n_flights,
    ROUND(PERCENTILE_DISC(0.25) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (act_ts - start_time)))::numeric, 1) AS act_minus_start_p25,
    ROUND(PERCENTILE_DISC(0.50) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (act_ts - start_time)))::numeric, 1) AS act_minus_start_p50,
    ROUND(PERCENTILE_DISC(0.75) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (act_ts - start_time)))::numeric, 1) AS act_minus_start_p75,
    ROUND(PERCENTILE_DISC(0.25) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (act_ts - end_time)))::numeric, 1) AS act_minus_end_p25,
    ROUND(PERCENTILE_DISC(0.50) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (act_ts - end_time)))::numeric, 1) AS act_minus_end_p50,
    ROUND(PERCENTILE_DISC(0.75) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (act_ts - end_time)))::numeric, 1) AS act_minus_end_p75,
    COUNT(*) FILTER (WHERE act_ts < start_time) AS actual_before_start,
    COUNT(*) FILTER (WHERE act_ts BETWEEN start_time AND end_time) AS actual_inside_track,
    COUNT(*) FILTER (WHERE act_ts > end_time) AS actual_after_end
FROM base
GROUP BY movement
ORDER BY movement;

-- 3c. actual_arr / actual_dep 与全量观测（含软删）高速段 (groundspeed >= 80 kt) 边界的相对时差（秒）
WITH hs AS (
    SELECT
        flight_pk,
        MIN(ts) AS all_start,
        MAX(ts) AS all_end,
        MIN(ts) FILTER (WHERE groundspeed >= 80) AS t_first_80,
        MAX(ts) FILTER (WHERE groundspeed >= 80) AS t_last_80
    FROM public.adsb_observations
    GROUP BY flight_pk
)
SELECT
    f.movement,
    COUNT(*) AS n_all,
    COUNT(h.t_last_80) AS n_with_gs80,
    ROUND(PERCENTILE_DISC(0.25) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (
        (CASE WHEN f.movement = 'arrival' THEN f.actual_arr ELSE f.actual_dep END) -
        (CASE WHEN f.movement = 'arrival' THEN h.t_last_80 ELSE h.t_first_80 END)
    )))::numeric, 1) AS diff_gs80_p25,
    ROUND(PERCENTILE_DISC(0.50) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (
        (CASE WHEN f.movement = 'arrival' THEN f.actual_arr ELSE f.actual_dep END) -
        (CASE WHEN f.movement = 'arrival' THEN h.t_last_80 ELSE h.t_first_80 END)
    )))::numeric, 1) AS diff_gs80_p50,
    ROUND(PERCENTILE_DISC(0.75) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (
        (CASE WHEN f.movement = 'arrival' THEN f.actual_arr ELSE f.actual_dep END) -
        (CASE WHEN f.movement = 'arrival' THEN h.t_last_80 ELSE h.t_first_80 END)
    )))::numeric, 1) AS diff_gs80_p75
FROM public.flights f
JOIN hs h ON h.flight_pk = f.flight_pk
WHERE (CASE WHEN f.movement = 'arrival' THEN f.actual_arr ELSE f.actual_dep END) IS NOT NULL
GROUP BY f.movement
ORDER BY f.movement;

-- -----------------------------------------------------------------------------
-- 4. 有效轨迹规模、时间间隔与空间跳变分布（未软删观测，按 ts, observation_id 排序）
-- -----------------------------------------------------------------------------
SELECT
    COALESCE(movement, 'ALL') AS movement,
    COUNT(*) AS total_flights,
    COUNT(*) FILTER (WHERE effective_point_count = 0) AS eff_0,
    COUNT(*) FILTER (WHERE effective_point_count BETWEEN 6 AND 9) AS eff_6_9,
    COUNT(*) FILTER (WHERE effective_point_count BETWEEN 10 AND 19) AS eff_10_19,
    COUNT(*) FILTER (WHERE effective_point_count BETWEEN 20 AND 49) AS eff_20_49,
    COUNT(*) FILTER (WHERE effective_point_count >= 50) AS eff_ge_50,
    PERCENTILE_DISC(0.10) WITHIN GROUP (ORDER BY effective_point_count) FILTER (WHERE effective_point_count > 0) AS eff_p10,
    PERCENTILE_DISC(0.50) WITHIN GROUP (ORDER BY effective_point_count) FILTER (WHERE effective_point_count > 0) AS eff_p50,
    PERCENTILE_DISC(0.90) WITHIN GROUP (ORDER BY effective_point_count) FILTER (WHERE effective_point_count > 0) AS eff_p90,
    MAX(effective_point_count) AS eff_max
FROM public.flights
GROUP BY ROLLUP(movement)
ORDER BY movement NULLS LAST;

WITH ordered AS (
    SELECT
        o.flight_pk,
        f.movement,
        o.ts,
        o.longitude,
        o.latitude,
        LAG(o.ts) OVER (PARTITION BY o.flight_pk ORDER BY o.ts, o.observation_id) AS prev_ts,
        LAG(o.longitude) OVER (PARTITION BY o.flight_pk ORDER BY o.ts, o.observation_id) AS prev_lon,
        LAG(o.latitude) OVER (PARTITION BY o.flight_pk ORDER BY o.ts, o.observation_id) AS prev_lat
    FROM public.adsb_observations o
    JOIN public.flights f ON f.flight_pk = o.flight_pk
    WHERE NOT o.deleted
),
steps AS (
    SELECT
        flight_pk,
        movement,
        EXTRACT(EPOCH FROM (ts - prev_ts)) AS dt_s,
        SQRT(
            POWER((latitude - prev_lat) * 111132.92, 2) +
            POWER((longitude - prev_lon) * 111319.49 * COS(RADIANS((latitude + prev_lat) / 2.0)), 2)
        ) AS dist_m
    FROM ordered
    WHERE prev_ts IS NOT NULL
)
SELECT
    movement,
    COUNT(*) AS total_steps,
    COUNT(*) FILTER (WHERE dt_s <= 0) AS nonpos_dt_steps,
    COUNT(*) FILTER (WHERE dt_s > 0 AND dt_s <= 5) AS dt_le_5s,
    COUNT(*) FILTER (WHERE dt_s > 5 AND dt_s <= 15) AS dt_5_15s,
    COUNT(*) FILTER (WHERE dt_s > 15 AND dt_s <= 30) AS dt_15_30s,
    COUNT(*) FILTER (WHERE dt_s > 30 AND dt_s <= 60) AS dt_30_60s,
    COUNT(*) FILTER (WHERE dt_s > 60) AS dt_gt_60s,
    ROUND(PERCENTILE_DISC(0.50) WITHIN GROUP (ORDER BY dt_s)::numeric, 1) AS dt_p50,
    ROUND(PERCENTILE_DISC(0.90) WITHIN GROUP (ORDER BY dt_s)::numeric, 1) AS dt_p90,
    ROUND(PERCENTILE_DISC(0.99) WITHIN GROUP (ORDER BY dt_s)::numeric, 1) AS dt_p99,
    ROUND(MAX(dt_s)::numeric, 1) AS dt_max,
    ROUND(PERCENTILE_DISC(0.50) WITHIN GROUP (ORDER BY dist_m)::numeric, 1) AS dist_p50,
    ROUND(PERCENTILE_DISC(0.90) WITHIN GROUP (ORDER BY dist_m)::numeric, 1) AS dist_p90,
    ROUND(PERCENTILE_DISC(0.99) WITHIN GROUP (ORDER BY dist_m)::numeric, 1) AS dist_p99,
    ROUND(MAX(dist_m)::numeric, 1) AS dist_max,
    COUNT(*) FILTER (WHERE dist_m - 40.0 * dt_s > 45.0) AS jump_gt_45m_steps,
    COUNT(DISTINCT flight_pk) FILTER (WHERE dist_m - 40.0 * dt_s > 45.0) AS flights_with_jump_gt_45m,
    COUNT(DISTINCT flight_pk) FILTER (WHERE dt_s > 60) AS flights_with_dt_gt_60s
FROM steps
GROUP BY movement
ORDER BY movement;

-- -----------------------------------------------------------------------------
-- 5. Matcher 成功率、失败原因与匹配阶段分布（按 graph_id 隔离统计）
-- -----------------------------------------------------------------------------
SELECT
    graph_id,
    COUNT(*) AS matched_rows,
    COUNT(*) FILTER (WHERE status = 'success') AS success_cnt,
    COUNT(*) FILTER (WHERE status = 'failed') AS failed_cnt,
    COUNT(*) FILTER (WHERE phase1_succeeded IS TRUE) AS phase1_success_cnt,
    COUNT(*) FILTER (WHERE COALESCE(phase1_succeeded, FALSE) IS FALSE AND phase2_succeeded IS TRUE) AS phase2_success_cnt,
    COUNT(*) FILTER (WHERE route_id IS NOT NULL) AS linked_route_cnt,
    MIN(updated_at) AS min_updated_at,
    MAX(updated_at) AS max_updated_at
FROM public.flight_match_results
GROUP BY graph_id
ORDER BY max_updated_at DESC;

SELECT
    graph_id,
    movement,
    status,
    phase1_succeeded,
    phase2_succeeded,
    diagnostics->>'stage' AS match_stage,
    diagnostics->>'phase1_result' AS phase1_result,
    COUNT(*) AS cnt
FROM public.flight_match_results
GROUP BY graph_id, movement, status, phase1_succeeded, phase2_succeeded,
         diagnostics->>'stage', diagnostics->>'phase1_result'
ORDER BY graph_id, movement, cnt DESC;

SELECT
    graph_id,
    movement,
    COALESCE(failure_type, '<NULL>') AS failure_type,
    COALESCE(error_kind, '<NULL>') AS error_kind,
    COUNT(*) AS cnt
FROM public.flight_match_results
WHERE status = 'failed'
GROUP BY graph_id, movement, COALESCE(failure_type, '<NULL>'), COALESCE(error_kind, '<NULL>')
ORDER BY graph_id, movement, cnt DESC;

-- -----------------------------------------------------------------------------
-- 6. 路径库规模、审核状态、异常分布及引用频次
-- -----------------------------------------------------------------------------
SELECT
    graph_id,
    movement,
    status,
    source,
    anomaly_status,
    COUNT(*) AS route_cnt,
    ROUND(AVG(edge_count)::numeric, 1) AS avg_edges,
    ROUND(AVG(total_length_m)::numeric, 1) AS avg_len_m
FROM public.route_library
GROUP BY graph_id, movement, status, source, anomaly_status
ORDER BY graph_id, movement, route_cnt DESC;

SELECT
    r.graph_id,
    r.movement,
    r.status,
    elem->>'code' AS anomaly_code,
    COUNT(DISTINCT r.route_id) AS anomalous_route_cnt
FROM public.route_library r,
     LATERAL jsonb_array_elements(r.anomaly_reasons) AS elem
GROUP BY r.graph_id, r.movement, r.status, elem->>'code'
ORDER BY r.graph_id, r.movement, anomalous_route_cnt DESC;

WITH usage AS (
    SELECT graph_id, route_id, COUNT(*) AS match_cnt
    FROM public.flight_match_results
    WHERE route_id IS NOT NULL
    GROUP BY graph_id, route_id
)
SELECT
    r.graph_id,
    r.movement,
    COUNT(*) AS total_routes,
    COUNT(u.route_id) AS used_routes,
    COUNT(*) FILTER (WHERE u.match_cnt = 1) AS singleton_routes,
    COUNT(*) FILTER (WHERE u.match_cnt >= 5) AS ge5_routes,
    SUM(COALESCE(u.match_cnt, 0)) AS total_linked_matches,
    COUNT(DISTINCT (r.stand_ref, r.runway_ref)) AS distinct_od_pairs
FROM public.route_library r
LEFT JOIN usage u ON u.graph_id = r.graph_id AND u.route_id = r.route_id
GROUP BY r.graph_id, r.movement
ORDER BY r.graph_id, r.movement;

-- -----------------------------------------------------------------------------
-- 7. 六时刻估计所需轨迹片段完整性（对比 NOT deleted 与全量观测）
-- -----------------------------------------------------------------------------
SELECT
    deleted,
    COUNT(*) AS obs_cnt,
    COUNT(DISTINCT flight_pk) AS flight_cnt,
    ROUND(MIN(groundspeed)::numeric, 2) AS gs_min,
    ROUND(PERCENTILE_DISC(0.50) WITHIN GROUP (ORDER BY groundspeed)::numeric, 2) AS gs_p50,
    ROUND(PERCENTILE_DISC(0.90) WITHIN GROUP (ORDER BY groundspeed)::numeric, 2) AS gs_p90,
    ROUND(MAX(groundspeed)::numeric, 2) AS gs_max,
    COUNT(*) FILTER (WHERE groundspeed >= 60) AS gs_ge_60,
    COUNT(*) FILTER (WHERE groundspeed >= 80) AS gs_ge_80,
    COUNT(*) FILTER (WHERE groundspeed <= 2) AS gs_le_2
FROM public.adsb_observations
GROUP BY deleted
ORDER BY deleted;

WITH obs_per_flight AS (
    SELECT
        flight_pk,
        COUNT(*) FILTER (WHERE NOT deleted) AS act_n,
        COUNT(*) FILTER (WHERE NOT deleted AND groundspeed <= 2) AS act_gs_le2,
        COUNT(*) FILTER (WHERE NOT deleted AND groundspeed = 0) AS act_gs_eq0,
        MIN(ts) FILTER (WHERE NOT deleted AND groundspeed <= 2) AS act_t_first_le2,
        MAX(ts) FILTER (WHERE NOT deleted AND groundspeed <= 2) AS act_t_last_le2,
        MIN(ts) FILTER (WHERE NOT deleted AND groundspeed >= 5) AS act_t_first_ge5,
        MAX(ts) FILTER (WHERE NOT deleted AND groundspeed >= 5) AS act_t_last_ge5,
        SQRT(
            POWER((MAX(latitude) FILTER (WHERE NOT deleted) - MIN(latitude) FILTER (WHERE NOT deleted)) * 111132.92, 2) +
            POWER((MAX(longitude) FILTER (WHERE NOT deleted) - MIN(longitude) FILTER (WHERE NOT deleted)) * 85176.0, 2)
        ) AS act_span_m,
        COUNT(*) FILTER (WHERE groundspeed >= 60) AS all_gs_ge60,
        COUNT(*) FILTER (WHERE groundspeed >= 80) AS all_gs_ge80,
        COUNT(*) FILTER (WHERE groundspeed > 30 AND groundspeed < 80) AS all_gs_30_80
    FROM public.adsb_observations
    GROUP BY flight_pk
)
SELECT
    f.movement,
    COUNT(*) AS total_flights,
    COUNT(*) FILTER (WHERE o.act_n > 0) AS has_active_track,
    COUNT(*) FILTER (WHERE o.act_span_m >= 100) AS act_span_ge_100m,
    COUNT(*) FILTER (WHERE o.act_gs_le2 >= 1) AS act_has_gs_le2,
    COUNT(*) FILTER (WHERE o.act_gs_eq0 >= 1) AS act_has_gs0,
    COUNT(*) FILTER (
        WHERE (f.movement = 'arrival' AND o.act_t_first_ge5 < o.act_t_last_le2)
           OR (f.movement = 'departure' AND o.act_t_first_le2 < o.act_t_last_ge5)
    ) AS act_has_block_transition,
    COUNT(*) FILTER (WHERE o.all_gs_ge60 >= 1) AS all_has_gs60,
    COUNT(*) FILTER (WHERE o.all_gs_ge60 >= 3) AS all_has_3_gs60,
    COUNT(*) FILTER (WHERE o.all_gs_ge80 >= 1) AS all_has_gs80,
    COUNT(*) FILTER (WHERE o.all_gs_30_80 >= 1) AS all_has_mid_30_80,
    COUNT(*) FILTER (WHERE o.all_gs_ge60 >= 1 AND o.act_n > 0 AND o.act_gs_le2 >= 1) AS has_full_3seg
FROM public.flights f
JOIN obs_per_flight o ON o.flight_pk = f.flight_pk
GROUP BY f.movement
ORDER BY f.movement;

-- -----------------------------------------------------------------------------
-- 8. 跨月过站配对数据条件（基于 a_num + 核验后的 actual_arr / actual_dep）
-- -----------------------------------------------------------------------------
WITH events AS (
    SELECT
        flight_pk,
        a_num,
        movement,
        source_month,
        NULLIF(btrim(stand), '') AS stand,
        CASE WHEN movement = 'arrival' THEN actual_arr ELSE actual_dep END AS ev_ts
    FROM public.flights
    WHERE NULLIF(btrim(a_num), '') IS NOT NULL
      AND (CASE WHEN movement = 'arrival' THEN actual_arr ELSE actual_dep END) IS NOT NULL
),
ordered AS (
    SELECT
        *,
        LEAD(flight_pk) OVER (PARTITION BY a_num ORDER BY ev_ts, movement, flight_pk) AS next_pk,
        LEAD(movement) OVER (PARTITION BY a_num ORDER BY ev_ts, movement, flight_pk) AS next_mov,
        LEAD(ev_ts) OVER (PARTITION BY a_num ORDER BY ev_ts, movement, flight_pk) AS next_ts,
        LEAD(source_month) OVER (PARTITION BY a_num ORDER BY ev_ts, movement, flight_pk) AS next_month,
        LEAD(stand) OVER (PARTITION BY a_num ORDER BY ev_ts, movement, flight_pk) AS next_stand
    FROM events
),
pairs AS (
    SELECT
        flight_pk AS arr_pk,
        next_pk AS dep_pk,
        a_num,
        source_month AS arr_month,
        next_month AS dep_month,
        stand AS arr_stand,
        next_stand AS dep_stand,
        EXTRACT(EPOCH FROM (next_ts - ev_ts)) / 60.0 AS dwell_min
    FROM ordered
    WHERE movement = 'arrival' AND next_mov = 'departure'
)
SELECT
    COUNT(*) AS total_mutual_pairs,
    COUNT(DISTINCT a_num) AS distinct_aircraft_paired,
    COUNT(*) FILTER (WHERE arr_month <> dep_month) AS cross_month_pairs,
    COUNT(*) FILTER (WHERE dwell_min < 0) AS dwell_neg,
    COUNT(*) FILTER (WHERE dwell_min >= 0 AND dwell_min < 30) AS dwell_0_30m,
    COUNT(*) FILTER (WHERE dwell_min >= 30 AND dwell_min <= 180) AS dwell_30_180m,
    COUNT(*) FILTER (WHERE dwell_min > 180 AND dwell_min <= 720) AS dwell_3_12h,
    COUNT(*) FILTER (WHERE dwell_min > 720 AND dwell_min <= 1440) AS dwell_12_24h,
    COUNT(*) FILTER (WHERE dwell_min > 1440) AS dwell_gt_24h,
    ROUND(PERCENTILE_DISC(0.25) WITHIN GROUP (ORDER BY dwell_min)::numeric, 1) AS dwell_p25,
    ROUND(PERCENTILE_DISC(0.50) WITHIN GROUP (ORDER BY dwell_min)::numeric, 1) AS dwell_p50,
    ROUND(PERCENTILE_DISC(0.75) WITHIN GROUP (ORDER BY dwell_min)::numeric, 1) AS dwell_p75,
    COUNT(*) FILTER (WHERE arr_stand IS NOT NULL AND dep_stand IS NOT NULL AND arr_stand = dep_stand) AS stand_same,
    COUNT(*) FILTER (WHERE arr_stand IS NOT NULL AND dep_stand IS NOT NULL AND arr_stand <> dep_stand) AS stand_diff,
    COUNT(*) FILTER (WHERE arr_stand IS NULL AND dep_stand IS NOT NULL) AS arr_miss_dep_has,
    COUNT(*) FILTER (WHERE dwell_min <= 180 AND arr_stand IS NOT NULL AND dep_stand IS NOT NULL AND arr_stand = dep_stand) AS short_stand_same,
    COUNT(*) FILTER (WHERE dwell_min <= 180 AND arr_stand IS NOT NULL AND dep_stand IS NOT NULL AND arr_stand <> dep_stand) AS short_stand_diff,
    COUNT(*) FILTER (WHERE dwell_min <= 180 AND arr_stand IS NULL AND dep_stand IS NOT NULL) AS short_arr_miss_dep_has
FROM pairs;
