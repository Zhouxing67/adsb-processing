# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "duckdb>=1.2",
#   "psycopg[binary]>=3.2",
# ]
# ///
"""Standalone CLI to ingest monthly raw ADS-B CSV files into PostgreSQL.

Designed to be copied directly onto the remote server where raw ADS-B CSVs and
PostgreSQL live, with zero dependency on the rest of the repository:

    ADSB_PG_DSN='postgresql://postgres:PASS@127.0.0.1:5432/adsb' \\
      uv run ingest_csv_to_postgres.py /data/M_adsb_data_2024-06.csv

Architecture:
  - DuckDB (in-memory + spatial extension) handles all heavy data processing in SQL:
    multi-threaded CSV reading, GeoJSON airport boundary filtering (ST_Read / ST_Contains),
    groundspeed unit conversion (km/h -> kt), Beijing->UTC conversion, deduplication,
    and per-flight aggregation.
  - Python + psycopg orchestrates only the workflow: fail-fast schema verification
    (DDL lives exclusively in sql/schema/), UTC partition creation, idempotent
    single-transaction upsert into public.flights, streaming COPY into
    public.adsb_observations, and public.ingest_batches bookkeeping.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import psycopg

KMH_TO_KT = 0.54
COPY_FETCH_BATCH = 50_000
SOURCE_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
FILENAME_MONTH_RE = re.compile(r"(?<!\d)(20\d{2}-(?:0[1-9]|1[0-2]))(?!\d)")

REQUIRED_TABLES = (
    "public.flights",
    "public.adsb_observations",
    "public.ingest_batches",
)
REQUIRED_PARTITION_FUNC = "public.ensure_observations_month_partition(timestamp with time zone)"


@dataclass(frozen=True)
class IngestSummary:
    arr_flights: int
    arr_rows: int
    dep_flights: int
    dep_rows: int
    utc_months: tuple[datetime, ...]


def _normalize_psycopg_dsn(dsn: str) -> str:
    cleaned = dsn.strip()
    if not cleaned:
        raise ValueError("PostgreSQL DSN must be non-empty")
    if cleaned.startswith("postgresql+psycopg://"):
        return "postgresql://" + cleaned.removeprefix("postgresql+psycopg://")
    if cleaned.startswith("postgres://"):
        return "postgresql://" + cleaned.removeprefix("postgres://")
    return cleaned


def resolve_pg_dsn(cli_dsn: str | None, *, config_path: Path | None = None) -> str:
    """Resolve PostgreSQL DSN from CLI flag, env vars, or optional config.local.toml."""
    if cli_dsn and cli_dsn.strip():
        return _normalize_psycopg_dsn(cli_dsn)

    for env_key in ("ADSB_PG_DSN", "DATABASE_URL"):
        env_val = os.environ.get(env_key, "").strip()
        if env_val:
            return _normalize_psycopg_dsn(env_val)

    cfg = config_path if config_path is not None else Path("config.local.toml")
    if cfg.is_file():
        data = tomllib.loads(cfg.read_text(encoding="utf-8"))
        dsn = (data.get("database") or {}).get("dsn")
        if dsn and str(dsn).strip():
            return _normalize_psycopg_dsn(str(dsn))

    raise ValueError(
        "Missing PostgreSQL DSN. Provide --pg-dsn, set ADSB_PG_DSN / DATABASE_URL, "
        "or configure [database].dsn in config.local.toml."
    )


def resolve_boundary_path(cli_path: Path | None) -> Path:
    """Locate airport_boundary.geojson from CLI flag, CWD, script dir, or repo path."""
    if cli_path is not None:
        if not cli_path.is_file():
            raise FileNotFoundError(f"Airport boundary GeoJSON not found: {cli_path}")
        return cli_path

    candidates = (
        Path("airport_boundary.geojson"),
        Path(__file__).resolve().parent / "airport_boundary.geojson",
        Path("data/Geojson/airport_boundary.geojson"),
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    searched = ", ".join(str(p) for p in candidates)
    raise FileNotFoundError(
        f"Airport boundary GeoJSON not found (searched: {searched}). "
        "Pass --boundary-path explicitly."
    )


def resolve_source_month(csv_path: Path, explicit_month: str | None) -> str:
    """Validate explicit source_month or infer YYYY-MM from the CSV filename."""
    if explicit_month is not None:
        month = explicit_month.strip()
        if not SOURCE_MONTH_RE.match(month):
            raise ValueError(
                f"Invalid --source-month {explicit_month!r}; expected YYYY-MM (e.g. 2024-06)."
            )
        return month

    match = FILENAME_MONTH_RE.search(csv_path.name)
    if match:
        return match.group(1)

    raise ValueError(
        f"Cannot infer YYYY-MM source month from filename {csv_path.name!r}; "
        "pass --source-month explicitly (e.g. --source-month 2024-06)."
    )


def verify_schema_ready(cur: Any) -> None:
    """Fail fast if canonical tables or partition helper have not been initialized."""
    missing_tables: list[str] = []
    for table_name in REQUIRED_TABLES:
        row = cur.execute("SELECT to_regclass(%s)", (table_name,)).fetchone()
        if not row or row[0] is None:
            missing_tables.append(table_name)

    func_row = cur.execute("SELECT to_regprocedure(%s)", (REQUIRED_PARTITION_FUNC,)).fetchone()
    missing_func = not func_row or func_row[0] is None

    if missing_tables or missing_func:
        missing_parts: list[str] = []
        if missing_tables:
            missing_parts.append("tables: " + ", ".join(missing_tables))
        if missing_func:
            missing_parts.append(f"function: {REQUIRED_PARTITION_FUNC}")
        raise RuntimeError(
            "PostgreSQL schema is not initialized ("
            + "; ".join(missing_parts)
            + "). Initialize the database first with: "
            "psql <dsn> -f sql/schema/01_core_tables.sql"
        )


def batch_already_ingested(cur: Any, source_month: str) -> bool:
    row = cur.execute(
        "SELECT 1 FROM public.ingest_batches WHERE source_month = %s",
        (source_month,),
    ).fetchone()
    return row is not None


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
    if "iata" in columns:
        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE airport_boundary AS
            WITH unioned AS (
                SELECT ST_Union_Agg(geom) AS geom
                FROM ST_Read(?)
                WHERE UPPER(TRIM(CAST(iata AS VARCHAR))) = UPPER(?)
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
            [str(boundary_path), airport_iata],
        )
    else:
        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE airport_boundary AS
            WITH unioned AS (
                SELECT ST_Union_Agg(geom) AS geom
                FROM ST_Read(?)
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
            [str(boundary_path)],
        )

    count_row = con.execute("SELECT COUNT(*) FROM airport_boundary").fetchone()
    if not count_row or int(count_row[0]) == 0:
        raise ValueError(f"Airport IATA {airport_iata!r} not found in {boundary_path}")


def build_surface_tables(
    con: duckdb.DuckDBPyConnection,
    csv_path: Path,
    source_month: str,
    *,
    airport_name: str = "北京首都",
    max_groundspeed_kt: float = 30.0,
    spatial_predicate: str = "ST_Contains(b.geom, ST_Point(p.longitude, p.latitude))",
) -> IngestSummary:
    """Run the DuckDB SQL pipeline to filter, deduplicate, and aggregate surface ADS-B data."""
    con.execute("SET TimeZone = 'UTC'")

    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE surface_obs AS
        WITH parsed AS (
            SELECT
                NULLIF(TRIM(fnum), '') AS number,
                NULLIF(TRIM(org_name), '') AS org_name,
                NULLIF(TRIM(dst_name), '') AS dst_name,
                NULLIF(TRIM(r_type), '') AS r_type,
                UPPER(NULLIF(TRIM(a_num), '')) AS a_num,
                NULLIF(TRIM(org_runway), '') AS org_runway,
                NULLIF(TRIM(dst_runway), '') AS dst_runway,
                NULLIF(TRIM(dep_stand_position), '') AS dep_stand_position,
                NULLIF(TRIM(arr_stand_position), '') AS arr_stand_position,
                TRY_CAST(NULLIF(TRIM(sche_dep), '') AS TIMESTAMP) AS sche_dep_local,
                TRY_CAST(NULLIF(TRIM(sche_arr), '') AS TIMESTAMP) AS sche_arr_local,
                TRY_CAST(NULLIF(TRIM(actual_dep), '') AS TIMESTAMP) AS actual_dep_local,
                TRY_CAST(NULLIF(TRIM(actual_arr), '') AS TIMESTAMP) AS actual_arr_local,
                TRY_CAST(NULLIF(TRIM(time_), '') AS TIMESTAMP) AS ts_local,
                TRY_CAST(NULLIF(TRIM(lon), '') AS DOUBLE) AS longitude,
                TRY_CAST(NULLIF(TRIM(lat), '') AS DOUBLE) AS latitude,
                TRY_CAST(NULLIF(TRIM(height), '') AS DOUBLE) AS altitude,
                TRY_CAST(NULLIF(TRIM(speed), '') AS DOUBLE) * ? AS groundspeed,
                TRY_CAST(NULLIF(TRIM(vspeed), '') AS DOUBLE) AS vertical_rate,
                TRY_CAST(NULLIF(TRIM(angle), '') AS DOUBLE) AS track
            FROM read_csv(
                ?,
                all_varchar = true,
                header = true,
                ignore_errors = true,
                strict_mode = false
            )
        ),
        filtered AS (
            SELECT
                CASE
                    WHEN p.dst_name = ? THEN 'arrival'
                    WHEN p.org_name = ? THEN 'departure'
                END AS movement,
                CASE
                    WHEN p.dst_name = ? THEN p.actual_arr_local
                    WHEN p.org_name = ? THEN p.actual_dep_local
                END AS actual_local,
                CASE
                    WHEN p.dst_name = ? THEN p.arr_stand_position
                    WHEN p.org_name = ? THEN p.dep_stand_position
                END AS stand_raw,
                p.*
            FROM parsed p
            CROSS JOIN airport_boundary b
            WHERE p.longitude IS NOT NULL
              AND p.latitude IS NOT NULL
              AND isfinite(p.longitude)
              AND isfinite(p.latitude)
              AND p.longitude BETWEEN b.min_lon AND b.max_lon
              AND p.latitude BETWEEN b.min_lat AND b.max_lat
              AND {spatial_predicate}
              AND (p.groundspeed IS NULL OR (isfinite(p.groundspeed) AND p.groundspeed <= ?))
              AND p.number IS NOT NULL
              AND (p.dst_name = ? OR p.org_name = ?)
              AND p.ts_local IS NOT NULL
        ),
        normalized AS (
            SELECT
                movement,
                number || '_' || strftime(actual_local, '%Y%m%d%H%M%S') AS flight_id,
                timezone('Asia/Shanghai', ts_local) AS ts,
                longitude,
                latitude,
                CASE WHEN isfinite(altitude) THEN altitude END AS altitude,
                CASE WHEN isfinite(groundspeed) THEN groundspeed END AS groundspeed,
                CASE WHEN isfinite(vertical_rate) THEN vertical_rate END AS vertical_rate,
                CASE WHEN isfinite(track) THEN track END AS track,
                number,
                a_num,
                r_type,
                org_name,
                dst_name,
                org_runway,
                dst_runway,
                stand_raw,
                CASE
                    WHEN sche_dep_local IS NOT NULL
                    THEN timezone('Asia/Shanghai', sche_dep_local)
                END AS sche_dep,
                CASE
                    WHEN sche_arr_local IS NOT NULL
                    THEN timezone('Asia/Shanghai', sche_arr_local)
                END AS sche_arr,
                CASE
                    WHEN actual_dep_local IS NOT NULL
                    THEN timezone('Asia/Shanghai', actual_dep_local)
                END AS actual_dep,
                CASE
                    WHEN actual_arr_local IS NOT NULL
                    THEN timezone('Asia/Shanghai', actual_arr_local)
                END AS actual_arr
            FROM filtered
            WHERE actual_local IS NOT NULL
        )
        SELECT *
        FROM normalized
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY movement, flight_id, ts, longitude, latitude
            ORDER BY 1
        ) = 1
        """,
        [
            KMH_TO_KT,
            str(csv_path),
            airport_name,
            airport_name,
            airport_name,
            airport_name,
            airport_name,
            airport_name,
            max_groundspeed_kt,
            airport_name,
            airport_name,
        ],
    )

    con.execute(
        """
        CREATE OR REPLACE TEMP TABLE flight_summaries AS
        SELECT
            movement,
            flight_id,
            CASE WHEN COUNT(DISTINCT number) = 1 THEN ANY_VALUE(number) END AS number,
            COUNT(DISTINCT number)::INTEGER AS number_count,
            LIST(DISTINCT number ORDER BY number) FILTER (WHERE number IS NOT NULL) AS numbers,
            CASE WHEN COUNT(DISTINCT a_num) = 1 THEN ANY_VALUE(a_num) END AS a_num,
            CASE WHEN COUNT(DISTINCT r_type) = 1 THEN ANY_VALUE(r_type) END AS r_type,
            CASE WHEN COUNT(DISTINCT org_name) = 1 THEN ANY_VALUE(org_name) END AS org_name,
            CASE WHEN COUNT(DISTINCT dst_name) = 1 THEN ANY_VALUE(dst_name) END AS dst_name,
            CASE WHEN COUNT(DISTINCT org_runway) = 1 THEN ANY_VALUE(org_runway) END AS org_runway,
            CASE WHEN COUNT(DISTINCT dst_runway) = 1 THEN ANY_VALUE(dst_runway) END AS dst_runway,
            LIST(DISTINCT org_runway ORDER BY org_runway)
                FILTER (WHERE org_runway IS NOT NULL) AS org_runways,
            LIST(DISTINCT dst_runway ORDER BY dst_runway)
                FILTER (WHERE dst_runway IS NOT NULL) AS dst_runways,
            CASE WHEN COUNT(DISTINCT stand_raw) = 1 THEN ANY_VALUE(stand_raw) END
                AS raw_stand_position,
            COUNT(DISTINCT stand_raw)::INTEGER AS stand_count,
            LIST(DISTINCT stand_raw ORDER BY stand_raw)
                FILTER (WHERE stand_raw IS NOT NULL) AS stands,
            CASE WHEN COUNT(DISTINCT sche_dep) = 1 THEN ANY_VALUE(sche_dep) END AS sche_dep,
            CASE WHEN COUNT(DISTINCT sche_arr) = 1 THEN ANY_VALUE(sche_arr) END AS sche_arr,
            CASE WHEN COUNT(DISTINCT actual_dep) = 1 THEN ANY_VALUE(actual_dep) END AS actual_dep,
            CASE WHEN COUNT(DISTINCT actual_arr) = 1 THEN ANY_VALUE(actual_arr) END AS actual_arr,
            MIN(ts) AS start_time,
            MAX(ts) AS end_time,
            COUNT(*)::INTEGER AS point_count
        FROM surface_obs
        GROUP BY movement, flight_id
        ORDER BY movement, flight_id
        """
    )

    stats = con.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN movement = 'arrival' THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN movement = 'arrival' THEN point_count ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN movement = 'departure' THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN movement = 'departure' THEN point_count ELSE 0 END), 0)
        FROM flight_summaries
        """
    ).fetchone()
    assert stats is not None

    month_rows = con.execute(
        """
        SELECT DISTINCT date_trunc('month', ts) AS month_start
        FROM surface_obs
        ORDER BY month_start
        """
    ).fetchall()

    return IngestSummary(
        arr_flights=int(stats[0]),
        arr_rows=int(stats[1]),
        dep_flights=int(stats[2]),
        dep_rows=int(stats[3]),
        utc_months=tuple(row[0] for row in month_rows),
    )


def _build_conflicts_json(
    movement: str,
    numbers: list[str] | None,
    stands: list[str] | None,
    org_runways: list[str] | None,
    dst_runways: list[str] | None,
) -> str:
    conflicts: dict[str, list[str]] = {}
    if numbers and len(numbers) > 1:
        conflicts["number"] = numbers
    if stands and len(stands) > 1:
        stand_col = "arr_stand_position" if movement == "arrival" else "dep_stand_position"
        conflicts[stand_col] = stands
    runways = dst_runways if movement == "arrival" else org_runways
    if runways and len(runways) > 1:
        runway_col = "dst_runway" if movement == "arrival" else "org_runway"
        conflicts[runway_col] = runways
    return json.dumps(conflicts, ensure_ascii=False)


def _write_to_postgres(
    duck_con: duckdb.DuckDBPyConnection,
    pg_dsn: str,
    source_month: str,
    csv_path: Path,
    summary: IngestSummary,
    *,
    note: str | None = None,
) -> None:
    with psycopg.connect(pg_dsn) as pg_con:
        with pg_con.cursor() as cur:
            for month_start in summary.utc_months:
                cur.execute("SELECT public.ensure_observations_month_partition(%s)", (month_start,))
        pg_con.commit()

        with pg_con.cursor() as cur:
            cur.execute(
                "DELETE FROM public.adsb_observations WHERE source_month = %s",
                (source_month,),
            )

            flight_pk_map: dict[tuple[str, str], int] = {}
            flight_rows = duck_con.execute(
                """
                SELECT
                    movement, flight_id, number, number_count, numbers,
                    a_num, r_type, org_name, dst_name, org_runway, dst_runway,
                    org_runways, dst_runways, raw_stand_position, stand_count, stands,
                    sche_dep, sche_arr, actual_dep, actual_arr,
                    start_time, end_time, point_count
                FROM flight_summaries
                ORDER BY movement, flight_id
                """
            ).fetchall()

            for row in flight_rows:
                (
                    movement,
                    flight_id,
                    number,
                    number_count,
                    numbers,
                    a_num,
                    r_type,
                    org_name,
                    dst_name,
                    org_runway,
                    dst_runway,
                    org_runways,
                    dst_runways,
                    raw_stand_position,
                    stand_count,
                    stands,
                    sche_dep,
                    sche_arr,
                    actual_dep,
                    actual_arr,
                    start_time,
                    end_time,
                    point_count,
                ) = row
                conflicts_json = _build_conflicts_json(
                    movement, numbers, stands, org_runways, dst_runways
                )
                pk_row = cur.execute(
                    """
                    INSERT INTO public.flights (
                        movement, flight_id, number, number_count, a_num, r_type,
                        org_name, dst_name, org_runway, dst_runway,
                        raw_stand_position, stand_count, conflict_fields,
                        sche_dep, sche_arr, actual_dep, actual_arr,
                        start_time, end_time, point_count, source_month
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s::jsonb,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s
                    )
                    ON CONFLICT (movement, flight_id) DO UPDATE SET
                        number = EXCLUDED.number,
                        number_count = EXCLUDED.number_count,
                        a_num = EXCLUDED.a_num,
                        r_type = EXCLUDED.r_type,
                        org_name = EXCLUDED.org_name,
                        dst_name = EXCLUDED.dst_name,
                        org_runway = EXCLUDED.org_runway,
                        dst_runway = EXCLUDED.dst_runway,
                        raw_stand_position = EXCLUDED.raw_stand_position,
                        stand_count = EXCLUDED.stand_count,
                        conflict_fields = EXCLUDED.conflict_fields,
                        sche_dep = EXCLUDED.sche_dep,
                        sche_arr = EXCLUDED.sche_arr,
                        actual_dep = EXCLUDED.actual_dep,
                        actual_arr = EXCLUDED.actual_arr,
                        start_time = EXCLUDED.start_time,
                        end_time = EXCLUDED.end_time,
                        point_count = EXCLUDED.point_count,
                        source_month = EXCLUDED.source_month,
                        updated_at = now()
                    RETURNING flight_pk
                    """,
                    (
                        movement,
                        flight_id,
                        number,
                        number_count,
                        a_num,
                        r_type,
                        org_name,
                        dst_name,
                        org_runway,
                        dst_runway,
                        raw_stand_position,
                        stand_count,
                        conflicts_json,
                        sche_dep,
                        sche_arr,
                        actual_dep,
                        actual_arr,
                        start_time,
                        end_time,
                        point_count,
                        source_month,
                    ),
                ).fetchone()
                assert pk_row is not None
                flight_pk_map[(movement, flight_id)] = int(pk_row[0])

            obs_cursor = duck_con.execute(
                """
                SELECT
                    movement, flight_id, ts, longitude, latitude,
                    altitude, groundspeed, vertical_rate, track
                FROM surface_obs
                ORDER BY movement, flight_id, ts
                """
            )
            with cur.copy(
                "COPY public.adsb_observations ("
                "flight_pk, ts, longitude, latitude, "
                "altitude, groundspeed, vertical_rate, track, source_month"
                ") FROM STDIN"
            ) as copy:
                while batch := obs_cursor.fetchmany(COPY_FETCH_BATCH):
                    for movement, flight_id, ts, lon, lat, alt, gs, vs, trk in batch:
                        fpk = flight_pk_map[(movement, flight_id)]
                        copy.write_row((fpk, ts, lon, lat, alt, gs, vs, trk, source_month))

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
        pg_con.commit()


def ingest_month_csv(
    csv_path: Path,
    source_month: str,
    pg_dsn: str | None,
    *,
    airport_name: str = "北京首都",
    airport_iata: str = "PEK",
    boundary_path: Path | None = None,
    max_groundspeed_kt: float = 30.0,
    skip_existing: bool = False,
    dry_run: bool = False,
    note: str | None = None,
) -> IngestSummary | None:
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    resolved_boundary = resolve_boundary_path(boundary_path)
    dsn = _normalize_psycopg_dsn(pg_dsn) if pg_dsn is not None else None

    if not dry_run:
        if not dsn:
            raise ValueError("PostgreSQL DSN is required unless --dry-run is set.")
        # Fast pre-flight check before scanning multi-GB CSVs; close connection before DuckDB scan.
        with psycopg.connect(dsn) as pg_con:
            with pg_con.cursor() as cur:
                verify_schema_ready(cur)
                if skip_existing and batch_already_ingested(cur, source_month):
                    print(
                        f"Skipping source_month={source_month}: already recorded in "
                        "public.ingest_batches (--skip-existing)."
                    )
                    return None

    print(f"Processing raw CSV with DuckDB: {csv_path} (source_month={source_month})")
    with duckdb.connect(":memory:") as duck_con:
        load_airport_boundary_table(duck_con, resolved_boundary, airport_iata)
        summary = build_surface_tables(
            duck_con,
            csv_path,
            source_month,
            airport_name=airport_name,
            max_groundspeed_kt=max_groundspeed_kt,
        )

        total_flights = summary.arr_flights + summary.dep_flights
        if total_flights == 0:
            print("No valid surface flights found; nothing written to PostgreSQL.")
            return summary

        if dry_run:
            month_labels = ", ".join(m.strftime("%Y-%m") for m in summary.utc_months)
            print(
                f"[dry-run] source_month={source_month} (UTC partitions: {month_labels}): "
                f"arrival=({summary.arr_flights:,} flights, {summary.arr_rows:,} obs), "
                f"departure=({summary.dep_flights:,} flights, {summary.dep_rows:,} obs)"
            )
            return summary

        assert dsn is not None
        _write_to_postgres(duck_con, dsn, source_month, csv_path, summary, note=note)

    print(
        f"Ingested source_month={source_month}: "
        f"arrival=({summary.arr_flights:,} flights, {summary.arr_rows:,} obs), "
        f"departure=({summary.dep_flights:,} flights, {summary.dep_rows:,} obs)"
    )
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Filter a monthly raw ADS-B CSV via DuckDB spatial and idempotently ingest it into "
            "PostgreSQL. Standalone script (no repository dependency; requires pre-initialized "
            "schema)."
        )
    )
    parser.add_argument("csv_path", type=Path, help="Path to raw monthly ADS-B CSV file")
    parser.add_argument(
        "--source-month",
        default=None,
        help="Batch month label YYYY-MM (inferred from filename if omitted)",
    )
    parser.add_argument(
        "--pg-dsn",
        type=str,
        default=None,
        help="PostgreSQL DSN (fallback: ADSB_PG_DSN, DATABASE_URL, or config.local.toml)",
    )
    parser.add_argument("--airport-name", default="北京首都")
    parser.add_argument("--airport-iata", default="PEK")
    parser.add_argument(
        "--boundary-path",
        type=Path,
        default=None,
        help=(
            "Path to airport boundary GeoJSON (default: ./airport_boundary.geojson, "
            "co-located with script, or data/Geojson/airport_boundary.geojson)"
        ),
    )
    parser.add_argument("--max-groundspeed-kt", type=float, default=30.0)
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip ingestion if source_month is already recorded in public.ingest_batches",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scan and filter CSV with DuckDB without connecting or writing to PostgreSQL",
    )
    parser.add_argument("--note", default=None, help="Optional note stored in ingest_batches")
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    source_month = resolve_source_month(args.csv_path, args.source_month)
    dsn = None if args.dry_run else resolve_pg_dsn(args.pg_dsn)
    ingest_month_csv(
        args.csv_path,
        source_month,
        dsn,
        airport_name=args.airport_name,
        airport_iata=args.airport_iata,
        boundary_path=args.boundary_path,
        max_groundspeed_kt=args.max_groundspeed_kt,
        skip_existing=args.skip_existing,
        dry_run=args.dry_run,
        note=args.note,
    )


if __name__ == "__main__":
    try:
        main()
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
