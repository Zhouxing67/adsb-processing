# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "duckdb>=1.2",
#   "psycopg[binary]>=3.2",
# ]
# ///
"""Standalone config-driven CLI to ingest monthly raw ADS-B CSV files into PostgreSQL.

Designed to be copied directly onto the remote server with zero repository dependency:

    # 1. First run generates ./ingest.toml and exits with instructions
    uv run ingest_csv_to_postgres.py

    # 2. Edit ingest.toml, then run again to ingest all configured batches
    uv run ingest_csv_to_postgres.py

Pipeline (per batch):
  1. Pre-flight: validate ingest.toml, verify files & PG schema, skip existing months.
  2. DuckDB (in-memory + spatial): read CSV, filter by airport boundary & groundspeed,
     convert km/h->kt and Asia/Shanghai->UTC, deduplicate, and cross-check data month.
  3. PostgreSQL (single transaction): COPY filtered observations into TEMP TABLE
     _staging_obs, then run pure SQL to upsert public.flights, INSERT...SELECT into
     public.adsb_observations, recompute affected cross-month summaries, and record
     the batch in public.ingest_batches.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import psycopg

KMH_TO_KT = 0.54
# DuckDB trim accepts a character set. Keep it identical to Python str.strip().
TRIM_CHARS = (
    "\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)
COPY_FETCH_BATCH = 50_000
DEFAULT_CONFIG_PATH = Path("ingest.toml")
SOURCE_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

REQUIRED_TABLES = (
    "public.flights",
    "public.adsb_observations",
    "public.ingest_batches",
    "public.issues",
)

DEFAULT_CONFIG_TEMPLATE = """\
# ADS-B 月度 CSV 入库配置
# 修改以下配置项后，重新运行脚本即可开始导入。

[database]
# PostgreSQL 连接串；留空时自动回退读取环境变量 ADSB_PG_DSN / DATABASE_URL 或 config.local.toml
dsn = ""

[airport]
name = "北京首都"
iata = "PEK"
# 相对路径按本配置文件所在目录解析；留空时自动搜索默认位置
boundary_path = "airport_boundary.geojson"
# 留空或注释掉表示入库阶段不做速度截断，由 sql/analysis/analyze_surface_thresholds.sql 统一实验过滤
# max_groundspeed_kt = 80.0

[options]
skip_existing = true   # 已在 public.ingest_batches 记录的月份自动跳过
dry_run = false        # 设为 true 时仅用 DuckDB 扫描校验与统计，不写库

# 按顺序显式声明要导入的批次（可添加多个 [[batches]] 块）
[[batches]]
month = "2024-09"
file = "adsb_data_2024-09-2.csv"
note = ""
"""

_STAGING_COLS = (
    "movement",
    "flight_id",
    "ts",
    "longitude",
    "latitude",
    "altitude",
    "groundspeed",
    "vertical_rate",
    "track",
    "number",
    "a_num",
    "r_type",
    "org_name",
    "dst_name",
    "org_runway",
    "dst_runway",
    "org_stand",
    "dst_stand",
    "sche_dep",
    "sche_arr",
    "actual_dep",
    "actual_arr",
)

_SQL_SURFACE_OBS = """
CREATE OR REPLACE TEMP TABLE surface_obs AS
WITH parsed AS (
    SELECT
        UPPER(NULLIF(TRIM(fnum, $trim_chars), '')) AS number,
        NULLIF(TRIM(org_name, $trim_chars), '') AS org_name,
        NULLIF(TRIM(dst_name, $trim_chars), '') AS dst_name,
        UPPER(NULLIF(TRIM(r_type, $trim_chars), '')) AS r_type,
        UPPER(NULLIF(TRIM(a_num, $trim_chars), '')) AS a_num,
        UPPER(NULLIF(TRIM(org_runway, $trim_chars), '')) AS org_runway,
        UPPER(NULLIF(TRIM(dst_runway, $trim_chars), '')) AS dst_runway,
        UPPER(NULLIF(TRIM(dep_stand_position, $trim_chars), '')) AS dep_stand_position,
        UPPER(NULLIF(TRIM(arr_stand_position, $trim_chars), '')) AS arr_stand_position,
        TRY_CAST(NULLIF(TRIM(sche_dep, $trim_chars), '') AS TIMESTAMP) AS sche_dep_local,
        TRY_CAST(NULLIF(TRIM(sche_arr, $trim_chars), '') AS TIMESTAMP) AS sche_arr_local,
        TRY_CAST(NULLIF(TRIM(actual_dep, $trim_chars), '') AS TIMESTAMP)
            AS actual_dep_local,
        TRY_CAST(NULLIF(TRIM(actual_arr, $trim_chars), '') AS TIMESTAMP)
            AS actual_arr_local,
        TRY_CAST(NULLIF(TRIM(time_, $trim_chars), '') AS TIMESTAMP) AS ts_local,
        TRY_CAST(NULLIF(TRIM(lon, $trim_chars), '') AS DOUBLE) AS longitude,
        TRY_CAST(NULLIF(TRIM(lat, $trim_chars), '') AS DOUBLE) AS latitude,
        TRY_CAST(NULLIF(TRIM(height, $trim_chars), '') AS DOUBLE) AS altitude,
        TRY_CAST(NULLIF(TRIM(speed, $trim_chars), '') AS DOUBLE) * $kmh_to_kt
            AS groundspeed,
        TRY_CAST(NULLIF(TRIM(vspeed, $trim_chars), '') AS DOUBLE) AS vertical_rate,
        TRY_CAST(NULLIF(TRIM(angle, $trim_chars), '') AS DOUBLE) AS track
    FROM (
        SELECT * FROM read_csv(
            $csv_path,
            all_varchar = true,
            header = true,
            ignore_errors = true,
            strict_mode = false
        )
        -- Supply schema for optional columns absent in older CSV headers.
        UNION ALL BY NAME
        SELECT NULL::VARCHAR AS a_num, NULL::VARCHAR AS org_runway,
               NULL::VARCHAR AS dst_runway, NULL::VARCHAR AS dep_stand_position,
               NULL::VARCHAR AS arr_stand_position
        WHERE FALSE
    ) AS raw_csv
),
filtered AS (
    SELECT
        CASE WHEN p.dst_name = $airport_name THEN 'arrival' ELSE 'departure' END AS movement,
        CASE WHEN p.dst_name = $airport_name THEN p.actual_arr_local ELSE p.actual_dep_local END
            AS actual_local,
        p.dep_stand_position AS org_stand,
        p.arr_stand_position AS dst_stand,
        p.*
    FROM parsed p
    CROSS JOIN airport_boundary b
    WHERE p.longitude IS NOT NULL AND p.latitude IS NOT NULL
      AND isfinite(p.longitude) AND isfinite(p.latitude)
      AND p.longitude BETWEEN b.min_lon AND b.max_lon
      AND p.latitude BETWEEN b.min_lat AND b.max_lat
      AND {spatial_predicate}
      AND {speed_predicate}
      AND p.number IS NOT NULL
      AND (p.dst_name = $airport_name OR p.org_name = $airport_name)
      AND p.ts_local IS NOT NULL
),
normalized AS (
    SELECT
        movement,
        number || '_' || strftime(actual_local, '%Y%m%d%H%M%S') AS flight_id,
        timezone('Asia/Shanghai', ts_local) AS ts,
        strftime(ts_local, '%Y-%m') AS local_month,
        longitude,
        latitude,
        CASE WHEN isfinite(altitude) THEN altitude END AS altitude,
        CASE WHEN isfinite(groundspeed) THEN groundspeed END AS groundspeed,
        CASE WHEN isfinite(vertical_rate) THEN vertical_rate END AS vertical_rate,
        CASE WHEN isfinite(track) THEN track END AS track,
        number, a_num, r_type, org_name, dst_name, org_runway, dst_runway, org_stand, dst_stand,
        CASE
            WHEN sche_dep_local IS NOT NULL THEN timezone('Asia/Shanghai', sche_dep_local)
        END AS sche_dep,
        CASE
            WHEN sche_arr_local IS NOT NULL THEN timezone('Asia/Shanghai', sche_arr_local)
        END AS sche_arr,
        CASE
            WHEN actual_dep_local IS NOT NULL THEN timezone('Asia/Shanghai', actual_dep_local)
        END AS actual_dep,
        CASE
            WHEN actual_arr_local IS NOT NULL THEN timezone('Asia/Shanghai', actual_arr_local)
        END AS actual_arr
    FROM filtered
    WHERE actual_local IS NOT NULL
)
SELECT *
FROM normalized
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY movement, flight_id, ts
    ORDER BY longitude, latitude
) = 1
"""

_SQL_CREATE_STAGING = """
CREATE TEMP TABLE _staging_obs (
    movement      TEXT NOT NULL,
    flight_id     TEXT NOT NULL,
    ts            TIMESTAMPTZ NOT NULL,
    longitude     DOUBLE PRECISION NOT NULL,
    latitude      DOUBLE PRECISION NOT NULL,
    altitude      REAL,
    groundspeed   REAL,
    vertical_rate REAL,
    track         REAL,
    number        TEXT,
    a_num         TEXT,
    r_type        TEXT,
    org_name      TEXT,
    dst_name      TEXT,
    org_runway    TEXT,
    dst_runway    TEXT,
    org_stand     TEXT,
    dst_stand     TEXT,
    sche_dep      TIMESTAMPTZ,
    sche_arr      TIMESTAMPTZ,
    actual_dep    TIMESTAMPTZ,
    actual_arr    TIMESTAMPTZ
) ON COMMIT DROP
"""

_SQL_BUILD_MERGED_FLIGHTS = """
CREATE TEMP TABLE _merged_flights ON COMMIT DROP AS
WITH per_flight AS (
    SELECT
        movement,
        flight_id,
        ARRAY_AGG(DISTINCT number ORDER BY number) FILTER (WHERE number IS NOT NULL) AS numbers,
        ARRAY_AGG(DISTINCT a_num ORDER BY a_num) FILTER (WHERE a_num IS NOT NULL) AS a_nums,
        ARRAY_AGG(DISTINCT r_type ORDER BY r_type) FILTER (WHERE r_type IS NOT NULL) AS r_types,
        ARRAY_AGG(DISTINCT org_name ORDER BY org_name)
            FILTER (WHERE org_name IS NOT NULL) AS org_names,
        ARRAY_AGG(DISTINCT dst_name ORDER BY dst_name)
            FILTER (WHERE dst_name IS NOT NULL) AS dst_names,
        ARRAY_AGG(DISTINCT org_runway ORDER BY org_runway)
            FILTER (WHERE org_runway IS NOT NULL) AS org_runways,
        ARRAY_AGG(DISTINCT dst_runway ORDER BY dst_runway)
            FILTER (WHERE dst_runway IS NOT NULL) AS dst_runways,
        ARRAY_AGG(DISTINCT org_stand ORDER BY org_stand)
            FILTER (WHERE org_stand IS NOT NULL) AS org_stands,
        ARRAY_AGG(DISTINCT dst_stand ORDER BY dst_stand)
            FILTER (WHERE dst_stand IS NOT NULL) AS dst_stands,
        ARRAY_AGG(DISTINCT sche_dep ORDER BY sche_dep)
            FILTER (WHERE sche_dep IS NOT NULL) AS sche_deps,
        ARRAY_AGG(DISTINCT sche_arr ORDER BY sche_arr)
            FILTER (WHERE sche_arr IS NOT NULL) AS sche_arrs,
        ARRAY_AGG(DISTINCT actual_dep ORDER BY actual_dep)
            FILTER (WHERE actual_dep IS NOT NULL) AS actual_deps,
        ARRAY_AGG(DISTINCT actual_arr ORDER BY actual_arr)
            FILTER (WHERE actual_arr IS NOT NULL) AS actual_arrs,
        MIN(ts) AS start_time,
        MAX(ts) AS end_time,
        COUNT(*)::INTEGER AS point_count,
        COUNT(DISTINCT (longitude, latitude))::INTEGER AS effective_point_count
    FROM _staging_obs
    GROUP BY movement, flight_id
)
SELECT
    p.movement,
    p.flight_id,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.numbers, ARRAY[]::TEXT[])) AS val
            UNION
            SELECT existing.number AS val WHERE existing.number IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS numbers,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.a_nums, ARRAY[]::TEXT[])) AS val
            UNION
            SELECT existing.a_num AS val WHERE existing.a_num IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS a_nums,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.r_types, ARRAY[]::TEXT[])) AS val
            UNION
            SELECT existing.r_type AS val WHERE existing.r_type IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS r_types,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.org_names, ARRAY[]::TEXT[])) AS val
            UNION
            SELECT existing.org_name AS val WHERE existing.org_name IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS org_names,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.dst_names, ARRAY[]::TEXT[])) AS val
            UNION
            SELECT existing.dst_name AS val WHERE existing.dst_name IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS dst_names,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.org_runways, ARRAY[]::TEXT[])) AS val
            UNION
            SELECT existing.org_runway AS val WHERE existing.org_runway IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS org_runways,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.dst_runways, ARRAY[]::TEXT[])) AS val
            UNION
            SELECT existing.dst_runway AS val WHERE existing.dst_runway IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS dst_runways,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.org_stands, ARRAY[]::TEXT[])) AS val
            UNION
            SELECT existing.org_stand AS val WHERE existing.org_stand IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS org_stands,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.dst_stands, ARRAY[]::TEXT[])) AS val
            UNION
            SELECT existing.dst_stand AS val WHERE existing.dst_stand IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS dst_stands,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(
                COALESCE(
                    CASE WHEN p.movement = 'departure' THEN p.org_runways ELSE p.dst_runways END,
                    ARRAY[]::TEXT[]
                )
            ) AS val
            UNION
            SELECT existing.runway AS val WHERE existing.runway IS NOT NULL
            UNION
            SELECT jsonb_array_elements_text(existing.conflict_fields -> 'runway') AS val
            WHERE jsonb_typeof(existing.conflict_fields -> 'runway') = 'array'
        ) u
        WHERE val IS NOT NULL
    ) AS local_runways,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(
                COALESCE(
                    CASE WHEN p.movement = 'departure' THEN p.org_stands ELSE p.dst_stands END,
                    ARRAY[]::TEXT[]
                )
            ) AS val
            UNION
            SELECT existing.stand AS val WHERE existing.stand IS NOT NULL
            UNION
            SELECT jsonb_array_elements_text(existing.conflict_fields -> 'stand') AS val
            WHERE jsonb_typeof(existing.conflict_fields -> 'stand') = 'array'
        ) u
        WHERE val IS NOT NULL
    ) AS local_stands,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.sche_deps, ARRAY[]::TIMESTAMPTZ[])) AS val
            UNION
            SELECT existing.sche_dep AS val WHERE existing.sche_dep IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS sche_deps,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.sche_arrs, ARRAY[]::TIMESTAMPTZ[])) AS val
            UNION
            SELECT existing.sche_arr AS val WHERE existing.sche_arr IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS sche_arrs,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.actual_deps, ARRAY[]::TIMESTAMPTZ[])) AS val
            UNION
            SELECT existing.actual_dep AS val WHERE existing.actual_dep IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS actual_deps,
    (
        SELECT ARRAY_AGG(DISTINCT val ORDER BY val)
        FROM (
            SELECT unnest(COALESCE(p.actual_arrs, ARRAY[]::TIMESTAMPTZ[])) AS val
            UNION
            SELECT existing.actual_arr AS val WHERE existing.actual_arr IS NOT NULL
        ) u
        WHERE val IS NOT NULL
    ) AS actual_arrs,
    p.start_time,
    p.end_time,
    p.point_count,
    p.effective_point_count
FROM per_flight p
LEFT JOIN public.flights existing
  ON existing.movement = p.movement
 AND existing.flight_id = p.flight_id
"""

_SQL_UPSERT_FLIGHTS_FROM_MERGED = """
INSERT INTO public.flights (
    movement, flight_id, number, a_num, r_type,
    org_name, dst_name, org_runway, dst_runway, org_stand, dst_stand,
    runway, stand, conflict_fields,
    sche_dep, sche_arr, actual_dep, actual_arr,
    start_time, end_time, point_count, effective_point_count, source_month
)
SELECT
    movement,
    flight_id,
    CASE WHEN cardinality(numbers) = 1 THEN numbers[1] END AS number,
    CASE WHEN cardinality(a_nums) = 1 THEN a_nums[1] END AS a_num,
    CASE WHEN cardinality(r_types) = 1 THEN r_types[1] END AS r_type,
    CASE WHEN cardinality(org_names) = 1 THEN org_names[1] END AS org_name,
    CASE WHEN cardinality(dst_names) = 1 THEN dst_names[1] END AS dst_name,
    CASE WHEN cardinality(org_runways) = 1 THEN org_runways[1] END AS org_runway,
    CASE WHEN cardinality(dst_runways) = 1 THEN dst_runways[1] END AS dst_runway,
    CASE WHEN cardinality(org_stands) = 1 THEN org_stands[1] END AS org_stand,
    CASE WHEN cardinality(dst_stands) = 1 THEN dst_stands[1] END AS dst_stand,
    CASE WHEN cardinality(local_runways) = 1 THEN local_runways[1] END AS runway,
    CASE WHEN cardinality(local_stands) = 1 THEN local_stands[1] END AS stand,
    jsonb_strip_nulls(jsonb_build_object(
        'stand',
        CASE WHEN cardinality(local_stands) > 1 THEN to_jsonb(local_stands) END,
        'runway',
        CASE WHEN cardinality(local_runways) > 1 THEN to_jsonb(local_runways) END
    )),
    CASE WHEN cardinality(sche_deps) = 1 THEN sche_deps[1] END AS sche_dep,
    CASE WHEN cardinality(sche_arrs) = 1 THEN sche_arrs[1] END AS sche_arr,
    CASE WHEN cardinality(actual_deps) = 1 THEN actual_deps[1] END AS actual_dep,
    CASE WHEN cardinality(actual_arrs) = 1 THEN actual_arrs[1] END AS actual_arr,
    start_time, end_time, point_count, effective_point_count, %(source_month)s
FROM _merged_flights
ON CONFLICT (movement, flight_id) DO UPDATE SET
    number = EXCLUDED.number,
    a_num = EXCLUDED.a_num,
    r_type = EXCLUDED.r_type,
    org_name = EXCLUDED.org_name,
    dst_name = EXCLUDED.dst_name,
    org_runway = EXCLUDED.org_runway,
    dst_runway = EXCLUDED.dst_runway,
    org_stand = EXCLUDED.org_stand,
    dst_stand = EXCLUDED.dst_stand,
    runway = EXCLUDED.runway,
    stand = EXCLUDED.stand,
    conflict_fields = EXCLUDED.conflict_fields,
    sche_dep = EXCLUDED.sche_dep,
    sche_arr = EXCLUDED.sche_arr,
    actual_dep = EXCLUDED.actual_dep,
    actual_arr = EXCLUDED.actual_arr,
    source_month = EXCLUDED.source_month,
    updated_at = now()
"""

_SQL_UPSERT_METADATA_CONFLICT_ISSUES = """
WITH conflicts AS (
    SELECT
        movement,
        flight_id,
        ARRAY_REMOVE(ARRAY[
            CASE WHEN cardinality(numbers) > 1 THEN 'number' END,
            CASE WHEN cardinality(a_nums) > 1 THEN 'a_num' END,
            CASE WHEN cardinality(r_types) > 1 THEN 'r_type' END,
            CASE WHEN cardinality(org_names) > 1 THEN 'org_name' END,
            CASE WHEN cardinality(dst_names) > 1 THEN 'dst_name' END,
            CASE WHEN cardinality(org_runways) > 1 THEN 'org_runway' END,
            CASE WHEN cardinality(dst_runways) > 1 THEN 'dst_runway' END,
            CASE WHEN cardinality(org_stands) > 1 THEN 'org_stand' END,
            CASE WHEN cardinality(dst_stands) > 1 THEN 'dst_stand' END,
            CASE
                WHEN cardinality(local_runways) > 1
                 AND NOT (
                     (movement = 'departure' AND cardinality(org_runways) > 1)
                     OR (movement = 'arrival' AND cardinality(dst_runways) > 1)
                 )
                THEN 'runway'
            END,
            CASE
                WHEN cardinality(local_stands) > 1
                 AND NOT (
                     (movement = 'departure' AND cardinality(org_stands) > 1)
                     OR (movement = 'arrival' AND cardinality(dst_stands) > 1)
                 )
                THEN 'stand'
            END,
            CASE WHEN cardinality(sche_deps) > 1 THEN 'sche_dep' END,
            CASE WHEN cardinality(sche_arrs) > 1 THEN 'sche_arr' END,
            CASE WHEN cardinality(actual_deps) > 1 THEN 'actual_dep' END,
            CASE WHEN cardinality(actual_arrs) > 1 THEN 'actual_arr' END
        ], NULL) AS conflict_names
    FROM _merged_flights
)
INSERT INTO public.issues (movement, flight_id, reason, graph_id)
SELECT
    movement,
    flight_id,
    '元数据冲突: ' || array_to_string(conflict_names, ', '),
    NULL
FROM conflicts
WHERE cardinality(conflict_names) > 0
ON CONFLICT (movement, flight_id) DO UPDATE SET
    reason = EXCLUDED.reason
"""

_SQL_INSERT_OBSERVATIONS_FROM_STAGING = """
INSERT INTO public.adsb_observations (
    flight_pk, ts, rk, longitude, latitude,
    altitude, groundspeed, vertical_rate, track, source_month
)
SELECT
    f.flight_pk, s.ts, 0, s.longitude, s.latitude,
    s.altitude, s.groundspeed, s.vertical_rate, s.track, %(source_month)s
FROM _staging_obs s
JOIN public.flights f
  ON f.movement = s.movement
 AND f.flight_id = s.flight_id
"""

_SQL_ASSIGN_AFFECTED_RK = """
WITH affected AS (
    SELECT flight_pk FROM _old_pks
    UNION
    SELECT f.flight_pk
    FROM (SELECT DISTINCT movement, flight_id FROM _staging_obs) s
    JOIN public.flights f USING (movement, flight_id)
),
first_seen AS (
    SELECT DISTINCT ON (o.flight_pk, o.longitude, o.latitude)
        o.flight_pk,
        o.longitude,
        o.latitude,
        o.ts AS first_ts,
        o.observation_id AS first_obs_id
    FROM public.adsb_observations o
    JOIN affected a ON a.flight_pk = o.flight_pk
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
"""

_SQL_RECOMPUTE_AFFECTED_SUMMARIES = """
WITH affected AS (
    SELECT flight_pk FROM _old_pks
    UNION
    SELECT f.flight_pk
    FROM (SELECT DISTINCT movement, flight_id FROM _staging_obs) s
    JOIN public.flights f USING (movement, flight_id)
),
agg AS (
    SELECT
        a.flight_pk,
        MIN(o.ts) AS start_time,
        MAX(o.ts) AS end_time,
        COUNT(o.ts)::INTEGER AS point_count,
        COUNT(DISTINCT (o.longitude, o.latitude)) FILTER (WHERE o.ts IS NOT NULL)::INTEGER
            AS effective_point_count
    FROM affected a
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
WHERE f.flight_pk = agg.flight_pk
"""


@dataclass(frozen=True)
class BatchSpec:
    month: str
    file: Path
    note: str | None = None


@dataclass(frozen=True)
class IngestConfig:
    pg_dsn: str | None
    airport_name: str
    airport_iata: str
    boundary_path: Path
    max_groundspeed_kt: float | None
    skip_existing: bool
    dry_run: bool
    batches: tuple[BatchSpec, ...]


@dataclass(frozen=True)
class IngestSummary:
    arr_flights: int
    arr_rows: int
    dep_flights: int
    dep_rows: int


# ---------------------------------------------------------------------------
# 1. Configuration & Pre-flight Checks
# ---------------------------------------------------------------------------


def _normalize_psycopg_dsn(dsn: str) -> str:
    cleaned = dsn.strip()
    if not cleaned:
        raise ValueError("PostgreSQL DSN must be non-empty")
    for prefix in ("postgresql+psycopg://", "postgres://"):
        if cleaned.startswith(prefix):
            return "postgresql://" + cleaned.removeprefix(prefix)
    return cleaned


def resolve_pg_dsn(config_dsn: str | None, *, fallback_config_path: Path | None = None) -> str:
    """Resolve PostgreSQL DSN from ingest.toml, env vars, or optional config.local.toml."""
    if config_dsn and config_dsn.strip():
        return _normalize_psycopg_dsn(config_dsn)

    for env_key in ("ADSB_PG_DSN", "DATABASE_URL"):
        if env_val := os.environ.get(env_key, "").strip():
            return _normalize_psycopg_dsn(env_val)

    cfg = fallback_config_path if fallback_config_path is not None else Path("config.local.toml")
    if cfg.is_file():
        data = tomllib.loads(cfg.read_text(encoding="utf-8"))
        dsn = (data.get("database") or {}).get("dsn")
        if dsn and str(dsn).strip():
            return _normalize_psycopg_dsn(str(dsn))

    raise ValueError(
        "Missing PostgreSQL DSN. Set [database].dsn in ingest.toml, "
        "set ADSB_PG_DSN / DATABASE_URL, or configure [database].dsn in config.local.toml."
    )


def _resolve_path_from_base(raw: str, base_dir: Path) -> Path:
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (base_dir / path)


def resolve_boundary_path(raw_path: str | Path | None, *, base_dir: Path | None = None) -> Path:
    """Locate airport_boundary.geojson from config, config dir, script dir, or repo path."""
    root = base_dir if base_dir is not None else Path.cwd()
    if raw_path is not None and str(raw_path).strip():
        candidate = (
            raw_path
            if isinstance(raw_path, Path) and raw_path.is_absolute()
            else _resolve_path_from_base(str(raw_path).strip(), root)
        )
        if not candidate.is_file():
            raise FileNotFoundError(f"Airport boundary GeoJSON not found: {candidate}")
        return candidate

    candidates = (
        root / "airport_boundary.geojson",
        Path(__file__).resolve().parent / "airport_boundary.geojson",
        Path("data/Geojson/airport_boundary.geojson"),
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    searched = ", ".join(str(p) for p in candidates)
    raise FileNotFoundError(
        f"Airport boundary GeoJSON not found (searched: {searched}). "
        "Configure [airport].boundary_path in ingest.toml."
    )


def write_default_config(config_path: Path) -> Path:
    """Create a starter ingest.toml template at config_path."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(DEFAULT_CONFIG_TEMPLATE, encoding="utf-8")
    return config_path


def load_config(config_path: Path, *, dry_run_override: bool = False) -> IngestConfig:
    """Load and validate ingest.toml (fail-fast on invalid months, duplicates, or missing files)."""
    data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    base_dir = config_path.resolve().parent

    db_cfg = data.get("database") or {}
    airport_cfg = data.get("airport") or {}
    options_cfg = data.get("options") or {}
    raw_batches = data.get("batches") or []

    if not isinstance(raw_batches, list) or not raw_batches:
        raise ValueError(f"No [[batches]] entries configured in {config_path}.")

    raw_max_speed = airport_cfg.get("max_groundspeed_kt")
    if raw_max_speed is None or (isinstance(raw_max_speed, str) and not raw_max_speed.strip()):
        max_groundspeed_kt: float | None = None
    else:
        max_groundspeed_kt = float(raw_max_speed)
        if max_groundspeed_kt <= 0:
            raise ValueError(f"[airport].max_groundspeed_kt must be > 0, got {max_groundspeed_kt}")

    boundary_path = resolve_boundary_path(airport_cfg.get("boundary_path"), base_dir=base_dir)

    batches: list[BatchSpec] = []
    seen_months: set[str] = set()
    for idx, entry in enumerate(raw_batches, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"batches[{idx}] must be a TOML table.")
        month = str(entry.get("month") or "").strip()
        if not SOURCE_MONTH_RE.match(month):
            raise ValueError(
                f"batches[{idx}].month={month!r} is invalid; expected YYYY-MM (e.g. 2024-09)."
            )
        if month in seen_months:
            raise ValueError(f"Duplicate batch month {month!r} in {config_path}.")
        seen_months.add(month)

        raw_file = str(entry.get("file") or "").strip()
        if not raw_file:
            raise ValueError(f"batches[{idx}].file is required for month={month!r}.")
        csv_path = _resolve_path_from_base(raw_file, base_dir)
        if not csv_path.is_file():
            raise FileNotFoundError(f"CSV file not found for month={month!r}: {csv_path}")

        raw_note = entry.get("note")
        note = str(raw_note).strip() if raw_note is not None else ""
        batches.append(BatchSpec(month=month, file=csv_path, note=note or None))

    raw_dsn = db_cfg.get("dsn")
    config_dsn = str(raw_dsn).strip() if raw_dsn is not None else None

    return IngestConfig(
        pg_dsn=config_dsn or None,
        airport_name=str(airport_cfg.get("name") or "北京首都").strip(),
        airport_iata=str(airport_cfg.get("iata") or "PEK").strip(),
        boundary_path=boundary_path,
        max_groundspeed_kt=max_groundspeed_kt,
        skip_existing=bool(options_cfg.get("skip_existing", True)),
        dry_run=dry_run_override or bool(options_cfg.get("dry_run", False)),
        batches=tuple(batches),
    )


def verify_schema_ready(cur: Any) -> None:
    """Fail fast if canonical tables have not been initialized."""
    missing = [
        table
        for table in REQUIRED_TABLES
        if not (row := cur.execute("SELECT to_regclass(%s)", (table,)).fetchone()) or row[0] is None
    ]
    if missing:
        raise RuntimeError(
            "PostgreSQL schema is not initialized (tables: "
            + ", ".join(missing)
            + "). Initialize the database first with: "
            "psql <dsn> -f sql/schema/create_core_tables.sql"
        )


def batch_already_ingested(cur: Any, source_month: str) -> bool:
    row = cur.execute(
        "SELECT 1 FROM public.ingest_batches WHERE source_month = %s",
        (source_month,),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# 2. DuckDB Surface Filtering & Month Cross-Check
# ---------------------------------------------------------------------------


def _ensure_spatial_extension(con: duckdb.DuckDBPyConnection) -> None:
    try:
        con.execute("LOAD spatial")
    except duckdb.IOException:
        con.execute("INSTALL spatial")
        con.execute("LOAD spatial")


def load_airport_boundary_table(
    con: duckdb.DuckDBPyConnection,
    boundary_path: Path,
    airport_iata: str,
) -> None:
    """Load airport boundary GeoJSON into TEMP TABLE airport_boundary via DuckDB spatial."""
    _ensure_spatial_extension(con)
    columns = {
        row[0].lower()
        for row in con.execute("DESCRIBE SELECT * FROM ST_Read(?)", [str(boundary_path)]).fetchall()
    }
    where_clause = (
        "WHERE UPPER(TRIM(CAST(iata AS VARCHAR))) = UPPER($airport_iata)"
        if "iata" in columns
        else ""
    )
    params = {"boundary_path": str(boundary_path)}
    if where_clause:
        params["airport_iata"] = airport_iata

    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE airport_boundary AS
        WITH unioned AS (
            SELECT ST_Union_Agg(geom) AS geom
            FROM ST_Read($boundary_path)
            {where_clause}
        )
        SELECT
            geom,
            ST_XMin(geom) AS min_lon,
            ST_XMax(geom) AS max_lon,
            ST_YMin(geom) AS min_lat,
            ST_YMax(geom) AS max_lat
        FROM unioned
        WHERE geom IS NOT NULL AND NOT ST_IsEmpty(geom)
        """,
        params,
    )

    count_row = con.execute("SELECT COUNT(*) FROM airport_boundary").fetchone()
    if not count_row or int(count_row[0]) == 0:
        raise ValueError(f"Airport IATA {airport_iata!r} not found in {boundary_path}")


def build_surface_observations(
    con: duckdb.DuckDBPyConnection,
    csv_path: Path,
    *,
    airport_name: str = "北京首都",
    max_groundspeed_kt: float | None = None,
    spatial_predicate: str = "ST_Contains(b.geom, ST_Point(p.longitude, p.latitude))",
) -> IngestSummary:
    """Filter, normalize, and deduplicate raw CSV observations into TEMP TABLE surface_obs."""
    con.execute("SET TimeZone = 'UTC'")
    params: dict[str, Any] = {
        "kmh_to_kt": KMH_TO_KT,
        "trim_chars": TRIM_CHARS,
        "csv_path": str(csv_path),
        "airport_name": airport_name,
    }
    if max_groundspeed_kt is None:
        speed_predicate = "TRUE"
    else:
        speed_predicate = (
            "(p.groundspeed IS NULL OR (isfinite(p.groundspeed) "
            "AND p.groundspeed <= $max_groundspeed_kt))"
        )
        params["max_groundspeed_kt"] = max_groundspeed_kt
    con.execute(
        _SQL_SURFACE_OBS.format(
            spatial_predicate=spatial_predicate,
            speed_predicate=speed_predicate,
        ),
        params,
    )
    stats = con.execute(
        """
        SELECT
            COUNT(DISTINCT flight_id) FILTER (WHERE movement = 'arrival'),
            COUNT(*) FILTER (WHERE movement = 'arrival'),
            COUNT(DISTINCT flight_id) FILTER (WHERE movement = 'departure'),
            COUNT(*) FILTER (WHERE movement = 'departure')
        FROM surface_obs
        """
    ).fetchone()
    assert stats is not None
    return IngestSummary(*(int(value) for value in stats))


def verify_dominant_month(con: duckdb.DuckDBPyConnection, expected_month: str) -> None:
    """Verify the dominant Beijing-time YYYY-MM in surface_obs matches the configured month."""
    row = con.execute(
        """
        SELECT local_month, COUNT(*) AS cnt, (SELECT COUNT(*) FROM surface_obs) AS total
        FROM surface_obs
        GROUP BY local_month
        ORDER BY cnt DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return
    dominant_month, count, total = str(row[0]), int(row[1]), int(row[2])
    if dominant_month != expected_month:
        raise ValueError(
            f"Data month mismatch: configured month={expected_month!r}, but CSV dominant "
            f"Beijing-time month is {dominant_month!r} ({count:,}/{total:,} observations)."
        )


# ---------------------------------------------------------------------------
# 3. PostgreSQL Staging & Pure SQL Ingestion
# ---------------------------------------------------------------------------


def _copy_observations_to_staging(cur: Any, duck_con: duckdb.DuckDBPyConnection) -> None:
    cols_sql = ", ".join(_STAGING_COLS)
    obs_cursor = duck_con.execute(f"SELECT {cols_sql} FROM surface_obs")
    with cur.copy(f"COPY _staging_obs ({cols_sql}) FROM STDIN") as copy:
        while batch := obs_cursor.fetchmany(COPY_FETCH_BATCH):
            for row in batch:
                copy.write_row(row)


def _record_ingest_batch(
    cur: Any,
    source_month: str,
    csv_path: Path,
    summary: IngestSummary,
    note: str | None,
) -> None:
    cur.execute(
        """
        INSERT INTO public.ingest_batches (
            source_month, source_file, imported_at,
            arr_rows, arr_flights, dep_rows, dep_flights, note
        ) VALUES (%s, %s, now(), %s, %s, %s, %s, %s)
        ON CONFLICT (source_month) DO UPDATE SET
            source_file = EXCLUDED.source_file,
            imported_at = EXCLUDED.imported_at,
            arr_rows = EXCLUDED.arr_rows,
            arr_flights = EXCLUDED.arr_flights,
            dep_rows = EXCLUDED.dep_rows,
            dep_flights = EXCLUDED.dep_flights,
            note = EXCLUDED.note
        """,
        (
            source_month,
            csv_path.name,
            summary.arr_rows,
            summary.arr_flights,
            summary.dep_rows,
            summary.dep_flights,
            note,
        ),
    )


def _write_to_postgres(
    duck_con: duckdb.DuckDBPyConnection,
    pg_dsn: str,
    source_month: str,
    csv_path: Path,
    summary: IngestSummary,
    *,
    note: str | None = None,
) -> None:
    """Load filtered observations into PG staging table and materialize flights/obs in pure SQL."""
    params = {"source_month": source_month}
    with psycopg.connect(pg_dsn) as pg_con:
        with pg_con.cursor() as cur:
            cur.execute(_SQL_CREATE_STAGING)
            _copy_observations_to_staging(cur, duck_con)

            cur.execute(
                """
                CREATE TEMP TABLE _old_pks ON COMMIT DROP AS
                SELECT DISTINCT flight_pk
                FROM public.adsb_observations
                WHERE source_month = %(source_month)s
                """,
                params,
            )
            cur.execute(
                "DELETE FROM public.adsb_observations WHERE source_month = %(source_month)s",
                params,
            )
            cur.execute(_SQL_BUILD_MERGED_FLIGHTS)
            cur.execute(_SQL_UPSERT_FLIGHTS_FROM_MERGED, params)
            cur.execute(_SQL_UPSERT_METADATA_CONFLICT_ISSUES)
            cur.execute(_SQL_INSERT_OBSERVATIONS_FROM_STAGING, params)
            cur.execute(_SQL_ASSIGN_AFFECTED_RK)
            cur.execute(_SQL_RECOMPUTE_AFFECTED_SUMMARIES)
            _record_ingest_batch(cur, source_month, csv_path, summary, note)
        pg_con.commit()


# ---------------------------------------------------------------------------
# 4. Orchestration & CLI
# ---------------------------------------------------------------------------


def ingest_batch(
    batch: BatchSpec,
    config: IngestConfig,
    pg_dsn: str | None,
) -> IngestSummary | None:
    if not config.dry_run:
        assert pg_dsn is not None
        with psycopg.connect(pg_dsn) as pg_con:
            with pg_con.cursor() as cur:
                if config.skip_existing and batch_already_ingested(cur, batch.month):
                    print(
                        f"Skipping month={batch.month}: already recorded in "
                        "public.ingest_batches (skip_existing=true)."
                    )
                    return None

    print(f"Processing CSV with DuckDB: {batch.file} (month={batch.month})")
    with duckdb.connect(":memory:") as duck_con:
        load_airport_boundary_table(duck_con, config.boundary_path, config.airport_iata)
        summary = build_surface_observations(
            duck_con,
            batch.file,
            airport_name=config.airport_name,
            max_groundspeed_kt=config.max_groundspeed_kt,
        )

        if summary.arr_flights + summary.dep_flights == 0:
            print(f"No valid surface flights found in {batch.file}; nothing written to PostgreSQL.")
            return summary

        verify_dominant_month(duck_con, batch.month)

        if config.dry_run:
            print(
                f"[dry-run] month={batch.month}: "
                f"arrival=({summary.arr_flights:,} flights, {summary.arr_rows:,} obs), "
                f"departure=({summary.dep_flights:,} flights, {summary.dep_rows:,} obs)"
            )
            return summary

        assert pg_dsn is not None
        _write_to_postgres(duck_con, pg_dsn, batch.month, batch.file, summary, note=batch.note)

    print(
        f"Ingested month={batch.month}: "
        f"arrival=({summary.arr_flights:,} flights, {summary.arr_rows:,} obs), "
        f"departure=({summary.dep_flights:,} flights, {summary.dep_rows:,} obs)"
    )
    return summary


def run_config(config: IngestConfig) -> list[IngestSummary | None]:
    pg_dsn = None if config.dry_run else resolve_pg_dsn(config.pg_dsn)
    if pg_dsn is not None:
        # Fail fast if PostgreSQL schema is not initialized before scanning any CSV.
        with psycopg.connect(pg_dsn) as pg_con:
            with pg_con.cursor() as cur:
                verify_schema_ready(cur)
    return [ingest_batch(batch, config, pg_dsn) for batch in config.batches]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Config-driven standalone ADS-B CSV ingestion into PostgreSQL. "
            "Generates a default ingest.toml on first run if missing."
        )
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"Path to TOML config file (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Override config to scan and validate CSVs with DuckDB without writing to PostgreSQL",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config_path: Path = args.config
    if not config_path.is_file():
        write_default_config(config_path)
        print(
            f"Generated default config at: {config_path.resolve()}\n"
            "Please edit [database], [airport], and [[batches]], then re-run this script."
        )
        return 0

    config = load_config(config_path, dry_run_override=args.dry_run)
    run_config(config)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
