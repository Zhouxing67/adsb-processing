-- 只读复核。固定报告所用路网，按报送事件时间和源文件月份分别计数。
WITH events AS (
    SELECT *, CASE WHEN movement = 'arrival' THEN actual_arr ELSE actual_dep END AS t
    FROM public.flights WHERE NULLIF(trim(a_num), '') IS NOT NULL
), pairs AS (
    SELECT *, lead(movement) OVER w AS next_mov, lead(stand) OVER w AS next_stand,
           lead(t) OVER w AS next_t, lead(source_month) OVER w AS next_month
    FROM events WHERE t IS NOT NULL
    WINDOW w AS (PARTITION BY a_num ORDER BY t, movement, flight_pk)
)
SELECT count(*) AS pairs, count(*) FILTER (WHERE source_month <> next_month) AS source_cross,
       count(*) FILTER (WHERE date_trunc('month', t AT TIME ZONE 'Asia/Shanghai')
                           <> date_trunc('month', next_t AT TIME ZONE 'Asia/Shanghai')) AS event_cross,
       count(*) FILTER (WHERE t = next_t) AS tied,
       count(*) FILTER (WHERE failure_type = 'missing_od') AS missing_od_paired,
       count(*) FILTER (WHERE failure_type = 'missing_od' AND nullif(trim(stand),'') IS NULL
                        AND nullif(trim(next_stand),'') IS NOT NULL
                        AND next_t - t > interval '0 seconds'
                        AND next_t - t <= interval '180 minutes') AS short_candidates
FROM pairs LEFT JOIN (SELECT movement, flight_id, failure_type FROM public.flight_match_results WHERE graph_id = 'sha256:6b917e29ca423b61bc8cd6420b69a03cfb8489e59949e3a49cc3c472bd91988b') AS matches
    USING (movement, flight_id)
WHERE movement = 'arrival' AND next_mov = 'departure';

SELECT status, anomaly_status, count(*)
FROM public.route_library
WHERE graph_id = 'sha256:6b917e29ca423b61bc8cd6420b69a03cfb8489e59949e3a49cc3c472bd91988b'
GROUP BY status, anomaly_status;

SELECT deleted, count(*), max(groundspeed), count(*) FILTER (WHERE groundspeed >= 60)
FROM public.adsb_observations GROUP BY deleted;
