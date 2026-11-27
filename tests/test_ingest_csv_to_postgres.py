"""Tests for the standalone PEP 723 DuckDB + PostgreSQL CSV ingestion script."""

from __future__ import annotations

import ast
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

duckdb = pytest.importorskip("duckdb")

from scripts import ingest_csv_to_postgres as ingest  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "ingest_csv_to_postgres.py"


def test_script_has_pep723_metadata_and_minimal_imports():
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    assert source.startswith("# /// script\n")
    assert "duckdb" in source
    assert "psycopg[binary]" in source

    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])

    forbidden = {
        "db",
        "config",
        "flight",
        "path_map",
        "airport_surface",
        "airport_workbench",
        "route_library",
        "utils",
        "geopandas",
        "pandas",
        "numpy",
        "shapely",
        "sqlalchemy",
    }
    assert imported.isdisjoint(forbidden), f"Unexpected imports: {sorted(imported & forbidden)}"


def test_resolve_source_month_infers_and_validates():
    assert ingest.resolve_source_month(Path("M_adsb_data_2024-06-2.csv"), None) == "2024-06"
    assert ingest.resolve_source_month(Path("/data/2025-11_pek.csv.gz"), None) == "2025-11"
    assert ingest.resolve_source_month(Path("raw.csv"), "2024-07") == "2024-07"

    with pytest.raises(ValueError, match="Invalid --source-month"):
        ingest.resolve_source_month(Path("raw.csv"), "2024-13")

    with pytest.raises(ValueError, match="Cannot infer YYYY-MM"):
        ingest.resolve_source_month(Path("raw_no_date.csv"), None)


def test_resolve_pg_dsn_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = tmp_path / "config.local.toml"
    cfg.write_text(
        '[database]\ndsn = "postgresql+psycopg://u:p@127.0.0.1:5432/from_toml"\n',
        encoding="utf-8",
    )

    monkeypatch.delenv("ADSB_PG_DSN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert ingest.resolve_pg_dsn(None, config_path=cfg) == "postgresql://u:p@127.0.0.1:5432/from_toml"

    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@127.0.0.1:5432/from_database_url")
    assert (
        ingest.resolve_pg_dsn(None, config_path=cfg)
        == "postgresql://u:p@127.0.0.1:5432/from_database_url"
    )

    monkeypatch.setenv("ADSB_PG_DSN", "postgresql://u:p@127.0.0.1:5432/from_adsb_env")
    assert (
        ingest.resolve_pg_dsn(None, config_path=cfg)
        == "postgresql://u:p@127.0.0.1:5432/from_adsb_env"
    )

    assert (
        ingest.resolve_pg_dsn("postgresql+psycopg://u:p@127.0.0.1:5432/from_cli", config_path=cfg)
        == "postgresql://u:p@127.0.0.1:5432/from_cli"
    )

    monkeypatch.delenv("ADSB_PG_DSN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValueError, match="Missing PostgreSQL DSN"):
        ingest.resolve_pg_dsn(None, config_path=tmp_path / "missing.toml")


class _FakeResult:
    def __init__(self, row: tuple[Any, ...] | None) -> None:
        self._row = row

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._row


class _FakeCursor:
    def __init__(self, existing: set[str]) -> None:
        self._existing = existing

    def execute(self, sql: str, params: tuple[Any, ...]) -> _FakeResult:
        target = params[0]
        return _FakeResult((target,) if target in self._existing else None)


def test_verify_schema_ready_fails_fast_when_missing():
    all_objects = {*ingest.REQUIRED_TABLES, ingest.REQUIRED_PARTITION_FUNC}
    ingest.verify_schema_ready(_FakeCursor(all_objects))

    with pytest.raises(RuntimeError, match="01_core_tables.sql"):
        ingest.verify_schema_ready(_FakeCursor({"public.flights"}))


def test_duckdb_pipeline_filters_dedups_and_aggregates(tmp_path: Path):
    csv_path = tmp_path / "M_adsb_data_2024-06.csv"
    csv_path.write_text(
        "\n".join(
            [
                "fnum,org_name,dst_name,r_type,a_num,org_runway,dst_runway,"
                "dep_stand_position,arr_stand_position,sche_dep,sche_arr,actual_dep,actual_arr,"
                "time_,lon,lat,height,speed,vspeed,angle",
                # Valid arrival surface point (01:05 Beijing on June 1 -> 2024-05-31 17:05 UTC)
                "CA1234,上海虹桥,北京首都,A320,b-1234,18L,36R,,501,"
                "2024-05-31 23:00:00,2024-06-01 01:00:00,2024-05-31 23:05:00,2024-06-01 01:02:00,"
                "2024-06-01 01:05:00,116.60,40.08,35,20,0,180",
                # Exact duplicate (ts, lon, lat) -> should be deduplicated
                "CA1234,上海虹桥,北京首都,A320,b-1234,18L,36R,,501,"
                "2024-05-31 23:00:00,2024-06-01 01:00:00,2024-05-31 23:05:00,2024-06-01 01:02:00,"
                "2024-06-01 01:05:00,116.60,40.08,35,20,0,180",
                # Second point for same arrival with conflicting stand 502 -> conflict recorded
                "CA1234,上海虹桥,北京首都,A320,b-1234,18L,36R,,502,"
                "2024-05-31 23:00:00,2024-06-01 01:00:00,2024-05-31 23:05:00,2024-06-01 01:02:00,"
                "2024-06-01 08:05:00,116.61,40.08,35,25,0,180",
                # Outside boundary bbox
                "CA1234,上海虹桥,北京首都,A320,b-1234,18L,36R,,501,"
                "2024-05-31 23:00:00,2024-06-01 01:00:00,2024-05-31 23:05:00,2024-06-01 01:02:00,"
                "2024-06-01 08:06:00,120.00,31.00,35,20,0,180",
                # Too fast (100 km/h -> 54 kt > 30 kt)
                "CA1234,上海虹桥,北京首都,A320,b-1234,18L,36R,,501,"
                "2024-05-31 23:00:00,2024-06-01 01:00:00,2024-05-31 23:05:00,2024-06-01 01:02:00,"
                "2024-06-01 08:07:00,116.60,40.08,35,100,0,180",
                # Malformed actual_dep -> silently skipped by TRY_CAST
                "CA9999,北京首都,广州白云,B738,b-9999,01,02R,302,,"
                "2024-06-01 11:00:00,2024-06-01 14:00:00,not-a-timestamp,2024-06-01 14:05:00,"
                "2024-06-01 11:05:00,116.60,40.08,35,15,0,90",
            ]
        ),
        encoding="utf-8",
    )

    with duckdb.connect(":memory:") as con:
        con.execute(
            """
            CREATE TEMP TABLE airport_boundary AS
            SELECT 116.5 AS min_lon, 116.7 AS max_lon, 40.0 AS min_lat, 40.15 AS max_lat
            """
        )
        summary = ingest.build_surface_tables(
            con,
            csv_path,
            "2024-06",
            spatial_predicate="TRUE",
        )

        assert summary.arr_flights == 1
        assert summary.arr_rows == 2
        assert summary.dep_flights == 0
        assert summary.dep_rows == 0
        assert summary.utc_months == (
            datetime(2024, 5, 1, 0, 0, tzinfo=timezone.utc),
            datetime(2024, 6, 1, 0, 0, tzinfo=timezone.utc),
        )

        flight_row = con.execute(
            """
            SELECT movement, flight_id, number, a_num, raw_stand_position, stand_count, stands,
                   point_count
            FROM flight_summaries
            """
        ).fetchone()
        assert flight_row == (
            "arrival",
            "CA1234_20240601010200",
            "CA1234",
            "B-1234",
            None,
            2,
            ["501", "502"],
            2,
        )

        conflicts = json.loads(
            ingest._build_conflicts_json("arrival", ["CA1234"], ["501", "502"], ["18L"], ["36R"])
        )
        assert conflicts == {"arr_stand_position": ["501", "502"]}
