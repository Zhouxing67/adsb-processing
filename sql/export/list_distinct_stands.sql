-- 去重机位清单，可导出带 stand 表头的 CSV 供 scripts/compare_stands.py 使用。
SELECT DISTINCT stand
FROM flights f
WHERE stand IS NOT NULL
  AND start_time IS NOT NULL
  AND end_time IS NOT NULL
ORDER BY stand;