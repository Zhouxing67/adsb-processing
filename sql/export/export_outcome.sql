SELECT rl.movement, rl.stand_ref, rl.runway_ref,
       f.flight_pk, f.source_month, f.flight_id, f.number, f.a_num, f.r_type, f.org_name, f.dst_name,
       f.start_time, f.end_time, f.point_count, f.effective_point_count,
       rl.route_id,
       rl.graph_id,
       rl.edges_json,
       rl.edge_count,
       rl.total_length_m
FROM public.flights f
         INNER JOIN public.flight_match_results fmr
                    ON f.movement = fmr.movement
                        AND f.flight_id = fmr.flight_id
         INNER JOIN public.route_library rl
                    ON fmr.route_id = rl.route_id
WHERE fmr.status = 'success'
  AND rl.status <> 'rejected'
  AND rl.graph_id = fmr.graph_id
  AND rl.graph_id = 'sha256:6b917e29ca423b61bc8cd6420b69a03cfb8489e59949e3a49cc3c472bd91988b'
  AND NOT EXISTS (SELECT 1
                  FROM public.issues i
                  WHERE i.movement = f.movement
                    AND i.flight_id = f.flight_id)
ORDER BY f.start_time
;

SELECT DISTINCT rl.graph_id
FROM route_library rl;