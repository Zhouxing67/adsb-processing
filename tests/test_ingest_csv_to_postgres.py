"""Tests for the standalone config-driven DuckDB + PostgreSQL CSV ingestion script."""

from __future__ import annotations

import ast
import tomllib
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


def test_first_run_generates_default_config_and_exits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    cfg = tmp_path / "ingest.toml"
    assert not cfg.exists()

    rc = ingest.main(["--config", str(cfg)])
    assert rc == 0
    assert cfg.is_file()
    parsed = tomllib.loads(cfg.read_text(encoding="utf-8"))
    assert parsed["airport"]["iata"] == "PEK"
    assert parsed["options"]["skip_existing"] is True
    assert len(parsed["batches"]) == 1
    assert "Generated default config" in capsys.readouterr().out


def test_load_config_resolves_relative_paths_and_validates_batches(tmp_path: Path):
    boundary = tmp_path / "airport_boundary.geojson"
    boundary.write_text("{}", encoding="utf-8")
    sep = tmp_path / "adsb_data_2024-09-2.csv"
    oct_ = tmp_path / "adsb_data_2024-10-2.csv"
    sep.write_text("", encoding="utf-8")
    oct_.write_text("", encoding="utf-8")

    cfg_path = tmp_path / "ingest.toml"
    cfg_path.write_text(
        """
[database]
dsn = "postgresql://u:p@127.0.0.1:5432/adsb"

[airport]
name = "北京首都"
iata = "PEK"
boundary_path = "airport_boundary.geojson"
max_groundspeed_kt = 28.0

[options]
skip_existing = false
dry_run = false

[[batches]]
month = "2024-09"
file = "adsb_data_2024-09-2.csv"
note = "september batch"

[[batches]]
month = "2024-10"
file = "adsb_data_2024-10-2.csv"
""",
        encoding="utf-8",
    )

    cfg = ingest.load_config(cfg_path, dry_run_override=True)
    assert cfg.pg_dsn == "postgresql://u:p@127.0.0.1:5432/adsb"
    assert cfg.boundary_path == boundary.resolve()
    assert cfg.max_groundspeed_kt == 28.0
    assert cfg.skip_existing is False
    assert cfg.dry_run is True
    assert cfg.batches == (
        ingest.BatchSpec(month="2024-09", file=sep.resolve(), note="september batch"),
        ingest.BatchSpec(month="2024-10", file=oct_.resolve(), note=None),
    )

    # Duplicate month fails fast
    cfg_path.write_text(
        """
[airport]
boundary_path = "airport_boundary.geojson"

[[batches]]
month = "2024-09"
file = "adsb_data_2024-09-2.csv"

[[batches]]
month = "2024-09"
file = "adsb_data_2024-10-2.csv"
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate batch month"):
        ingest.load_config(cfg_path)

    # Invalid month format fails fast
    cfg_path.write_text(
        """
[airport]
boundary_path = "airport_boundary.geojson"

[[batches]]
month = "2024-13"
file = "adsb_data_2024-09-2.csv"
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="expected YYYY-MM"):
        ingest.load_config(cfg_path)

    # Missing CSV file fails fast
    cfg_path.write_text(
        """
[airport]
boundary_path = "airport_boundary.geojson"

[[batches]]
month = "2024-11"
file = "missing_2024-11.csv"
""",
        encoding="utf-8",
    )
    with pytest.raises(FileNotFoundError, match="CSV file not found"):
        ingest.load_config(cfg_path)


def test_resolve_pg_dsn_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = tmp_path / "config.local.toml"
    cfg.write_text(
        '[database]\ndsn = "postgresql+psycopg://u:p@127.0.0.1:5432/from_toml"\n',
        encoding="utf-8",
    )

    monkeypatch.delenv("ADSB_PG_DSN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert (
        ingest.resolve_pg_dsn(None, fallback_config_path=cfg)
        == "postgresql://u:p@127.0.0.1:5432/from_toml"
    )

    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@127.0.0.1:5432/from_database_url")
    assert (
        ingest.resolve_pg_dsn(None, fallback_config_path=cfg)
        == "postgresql://u:p@127.0.0.1:5432/from_database_url"
    )

    monkeypatch.setenv("ADSB_PG_DSN", "postgresql://u:p@127.0.0.1:5432/from_adsb_env")
    assert (
        ingest.resolve_pg_dsn(None, fallback_config_path=cfg)
        == "postgresql://u:p@127.0.0.1:5432/from_adsb_env"
    )

    assert (
        ingest.resolve_pg_dsn(
            "postgresql+psycopg://u:p@127.0.0.1:5432/from_ingest_toml",
            fallback_config_path=cfg,
        )
        == "postgresql://u:p@127.0.0.1:5432/from_ingest_toml"
    )

    monkeypatch.delenv("ADSB_PG_DSN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValueError, match="Missing PostgreSQL DSN"):
        ingest.resolve_pg_dsn(None, fallback_config_path=tmp_path / "missing.toml")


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
    all_objects = set(ingest.REQUIRED_TABLES)
    ingest.verify_schema_ready(_FakeCursor(all_objects))

    with pytest.raises(RuntimeError, match="create_core_tables.sql"):
        ingest.verify_schema_ready(_FakeCursor({"public.flights"}))


def test_duckdb_pipeline_filters_dedups_and_verifies_dominant_month(tmp_path: Path):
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
                # Second point for same arrival with conflicting stand 502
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
        # Default (no speed filter): keeps the 54 kt runway point too
        unfiltered = ingest.build_surface_observations(con, csv_path, spatial_predicate="TRUE")
        assert unfiltered == ingest.IngestSummary(
            arr_flights=1, arr_rows=3, dep_flights=0, dep_rows=0
        )

        # Explicit speed cap: filters out the 54 kt point
        summary = ingest.build_surface_observations(
            con, csv_path, max_groundspeed_kt=30.0, spatial_predicate="TRUE"
        )

        assert summary == ingest.IngestSummary(arr_flights=1, arr_rows=2, dep_flights=0, dep_rows=0)
        ingest.verify_dominant_month(con, "2024-06")
        with pytest.raises(ValueError, match="Data month mismatch"):
            ingest.verify_dominant_month(con, "2024-07")

        rows = con.execute(
            "SELECT movement, flight_id, a_num, dst_stand FROM surface_obs ORDER BY ts"
        ).fetchall()
        assert rows == [
            ("arrival", "CA1234_20240601010200", "B-1234", "501"),
            ("arrival", "CA1234_20240601010200", "B-1234", "502"),
        ]


def test_july_csv_without_registration_runways_or_stands(tmp_path: Path):
    csv_path = tmp_path / "adsb_data_2024-07.csv"
    csv_path.write_text(
        "fid,fnum,org_name,dst_name,r_type,sche_dep,sche_arr,actual_dep,actual_arr,time_,"
        "lon,lat,height,speed,vspeed,angle,org_tinezone,dst_tinezone,actual_deptime,"
        "actual_arrtime,p_time\n"
        "0331687cc3cc26db2b38d64bf6c5a2c5,CA863,北京首都,雅典,Airbus A350-941,"
        "2024-07-01 02:30:00,2024-07-01 09:00:00,2024-07-01 03:53:00,2024-07-01 08:36:00,"
        "2024-07-01 03:26:55,116.6035,40.0744,0.0,3.704,-128.0,129.0,28800,10800,"
        "1719777180,1719794160,1719775615\n",
        encoding="utf-8",
    )
    with duckdb.connect() as con:
        con.execute(
            "CREATE TEMP TABLE airport_boundary AS SELECT "
            "116.5 AS min_lon, 116.7 AS max_lon, 40.0 AS min_lat, 40.15 AS max_lat"
        )
        summary = ingest.build_surface_observations(con, csv_path, spatial_predicate="TRUE")
        assert summary == ingest.IngestSummary(arr_flights=0, arr_rows=0, dep_flights=1, dep_rows=1)
        ingest.verify_dominant_month(con, "2024-07")
        assert con.execute(
            "SELECT flight_id, a_num, org_runway, dst_runway, org_stand, dst_stand FROM surface_obs"
        ).fetchone() == ("CA863_20240701035300", None, None, None, None, None)


def test_optional_time_field_drives_entire_ingest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import psycopg

    from tests.flight_database_fixture import reset_test_database

    # Reuse a real nullable destination so the extension test needs no schema changes.
    base = tuple(field for field in ingest.FLIGHT_FIELDS if field.name != "sche_arr")
    extra = ingest.FlightField("sche_arr", "local_time", source="extra_time", optional=True)
    monkeypatch.setattr(ingest, "_SQL", ingest._build_sql((*base, extra)))
    pg_dsn = ingest._normalize_psycopg_dsn(reset_test_database())
    header = (
        "fnum,org_name,dst_name,r_type,sche_dep,actual_dep,actual_arr,"
        "time_,lon,lat,height,speed,vspeed,angle"
    )
    expected = datetime(2024, 7, 1, 0, 30, tzinfo=timezone.utc)
    batches = [
        ("2024-06", "", "", None, None),
        ("2024-07", ",extra_time", ", 2024-07-01 08:30:00 ", expected, None),
        ("2024-08", ",extra_time", ",invalid", expected, None),
        ("2024-09", ",extra_time", ",2024-07-01 08:31:00", None, "元数据冲突: sche_arr"),
    ]
    with duckdb.connect() as con, psycopg.connect(pg_dsn, autocommit=True) as pg:
        con.execute(
            "CREATE TEMP TABLE airport_boundary AS SELECT "
            "116.5 AS min_lon, 116.7 AS max_lon, 40.0 AS min_lat, 40.15 AS max_lat"
        )
        for month, column, value, stored, reason in batches:
            path = tmp_path / f"{month}.csv"
            path.write_text(
                f"{header}{column}\n"
                "CA123,北京首都,上海虹桥,A320,,2024-06-30 23:58:00,,"
                f"{month}-01 00:01:00,116.60,40.08,35,10,0,180{value}\n",
                encoding="utf-8",
            )
            summary = ingest.build_surface_observations(con, path, spatial_predicate="TRUE")
            ingest._write_to_postgres(con, pg_dsn, month, path, summary)
            assert pg.execute(
                "SELECT sche_arr, conflict_fields, reason FROM public.flights "
                "LEFT JOIN public.issues USING (movement, flight_id)"
            ).fetchall() == [(stored, {}, reason)]


def test_fourteenth_field_does_not_shadow_flight_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The extra timestamp used to share "actual_local" with the flight ID expression.
    extra = ingest.FlightField("actual", "local_time", source="extra_time", optional=True)
    sql = ingest._build_sql((*ingest.FLIGHT_FIELDS, extra))
    monkeypatch.setattr(ingest, "_SQL", sql)
    path = tmp_path / "extra.csv"
    path.write_text(
        "fnum,org_name,dst_name,r_type,sche_dep,sche_arr,actual_dep,actual_arr,"
        "time_,lon,lat,height,speed,vspeed,angle,extra_time\n"
        "CA1,北京首都,上海虹桥,A320,,,2024-07-01 12:00:00,2024-07-01 13:00:00,"
        "2024-07-01 11:58:00,116.6,40.08,0,10,0,180,2024-07-01 15:00:00\n"
        "CA2,上海虹桥,北京首都,A320,,,2024-07-01 12:00:00,2024-07-01 13:00:00,"
        "2024-07-01 13:02:00,116.6,40.08,0,10,0,180,2024-07-01 15:00:00\n",
        encoding="utf-8",
    )
    with duckdb.connect() as con:
        con.execute(
            "CREATE TEMP TABLE airport_boundary AS SELECT "
            "116.5 AS min_lon, 116.7 AS max_lon, 40.0 AS min_lat, 40.15 AS max_lat"
        )
        ingest.build_surface_observations(con, path, spatial_predicate="TRUE")
        rows = con.execute(f"SELECT {sql.staging_columns} FROM surface_obs ORDER BY flight_id")
        columns = [col[0] for col in rows.description]
        assert columns[-14:] == [field.name for field in ingest.FLIGHT_FIELDS] + ["actual"]
        expected = datetime(2024, 7, 1, 7, tzinfo=timezone.utc)
        assert [(row[columns.index("flight_id")], row[-1]) for row in rows.fetchall()] == [
            ("CA1_20240701120000", expected),
            ("CA2_20240701130000", expected),
        ]
    assert "actual TIMESTAMPTZ" in sql.create_staging


@pytest.mark.parametrize(
    "name",
    ["a_num", "flight_id", "stand", "bad-name", "sche_dep_local", "_ingest_ts", "local_stand"],
)
def test_invalid_metadata_column_is_rejected(name: str) -> None:
    with pytest.raises(ValueError):
        ingest._build_sql((*ingest.FLIGHT_FIELDS, ingest.FlightField(name, "text")))


def test_cross_month_ingest_recomputes_flight_summary_across_months(tmp_path: Path):
    from adsb_processing.flight.database import FlightDatabase
    from tests.flight_database_fixture import reset_test_database

    dsn = reset_test_database()
    pg_dsn = ingest._normalize_psycopg_dsn(dsn)

    full_header = (
        "fnum,org_name,dst_name,r_type,a_num,org_runway,dst_runway,"
        "dep_stand_position,arr_stand_position,sche_dep,sche_arr,actual_dep,actual_arr,"
        "time_,lon,lat,height,speed,vspeed,angle"
    )
    sparse_header = (
        "fnum,org_name,dst_name,r_type,sche_dep,sche_arr,actual_dep,actual_arr,"
        "time_,lon,lat,height,speed,vspeed,angle"
    )
    june_csv = tmp_path / "M_adsb_data_2024-06.csv"
    june_csv.write_text(
        "\n".join(
            [
                full_header,
                "CA1234,上海虹桥,北京首都,A320,B-1234,18L,36R,,501,"
                "2024-06-30 22:00:00,2024-06-30 23:55:00,2024-06-30 22:05:00,2024-06-30 23:58:00,"
                "2024-06-30 23:59:00,116.60,40.08,35,20,0,180",
            ]
        ),
        encoding="utf-8",
    )
    july_csv = tmp_path / "M_adsb_data_2024-07.csv"
    july_csv.write_text(
        "\n".join(
            [
                sparse_header,
                "CA1234,上海虹桥,北京首都,A320,"
                "2024-06-30 22:00:00,2024-06-30 23:55:00,2024-06-30 22:05:00,2024-06-30 23:58:00,"
                "2024-07-01 00:02:00,116.61,40.08,35,18,0,180",
                # Stationary duplicate coordinate at a later timestamp -> counts in point_count,
                # not in effective_point_count.
                "CA1234,上海虹桥,北京首都,A320,"
                "2024-06-30 22:00:00,2024-06-30 23:55:00,2024-06-30 22:05:00,2024-06-30 23:58:00,"
                "2024-07-01 00:03:00,116.61,40.08,35,0,0,180",
            ]
        ),
        encoding="utf-8",
    )

    for csv_path, month in ((june_csv, "2024-06"), (july_csv, "2024-07")):
        with duckdb.connect(":memory:") as con:
            con.execute(
                """
                CREATE TEMP TABLE airport_boundary AS
                SELECT 116.5 AS min_lon, 116.7 AS max_lon, 40.0 AS min_lat, 40.15 AS max_lat
                """
            )
            summary = ingest.build_surface_observations(con, csv_path, spatial_predicate="TRUE")
            ingest.verify_dominant_month(con, month)
            ingest._write_to_postgres(con, pg_dsn, month, csv_path, summary)

    flight_db = FlightDatabase(dsn)
    try:
        keys = flight_db.catalogue.query_flight_keys()
        summaries = list(flight_db.catalogue.get_by_keys(keys).values())
        assert len(summaries) == 1
        assert summaries[0].flight_id == "CA1234_20240630235800"
        assert summaries[0].point_count == 3
        assert summaries[0].effective_point_count == 2
        assert summaries[0].stand_position == "501"
        assert summaries[0].runway == "36R"
        assert summaries[0].start_time == datetime(2024, 6, 30, 15, 59, tzinfo=timezone.utc)
        assert summaries[0].end_time == datetime(2024, 6, 30, 16, 3, tzinfo=timezone.utc)

        loaded = flight_db.observations.flight("arrival", "CA1234_20240630235800")
        assert len(loaded.observations) == 3
        assert loaded.effective_point_count == 2
    finally:
        flight_db.close()


def test_postgres_cross_month_ingest_preserves_stand_and_runway_conflicts(tmp_path: Path):
    """Cross-month first-time ingests accumulate stand/runway conflicts instead of overwriting."""
    import psycopg

    from tests.flight_database_fixture import reset_test_database

    dsn = reset_test_database()
    pg_dsn = ingest._normalize_psycopg_dsn(dsn)

    header = (
        "fnum,org_name,dst_name,r_type,a_num,org_runway,dst_runway,"
        "dep_stand_position,arr_stand_position,sche_dep,sche_arr,actual_dep,actual_arr,"
        "time_,lon,lat,height,speed,vspeed,angle"
    )
    june_csv = tmp_path / "M_adsb_data_2024-06.csv"
    june_csv.write_text(
        "\n".join(
            [
                header,
                # Arrival crossing midnight: June reports stand A1 and dst_runway 36R
                "CA1234,上海虹桥,北京首都,A320,B-1234,18L,36R,,A1,"
                "2024-06-30 22:00:00,2024-06-30 23:55:00,2024-06-30 22:05:00,2024-06-30 23:58:00,"
                "2024-06-30 23:59:00,116.60,40.08,35,20,0,180",
                # Departure crossing midnight: June reports stand D1 and org_runway 18R
                "CA5678,北京首都,上海虹桥,A320,B-5678,18R,36L,D1,,"
                "2024-06-30 23:55:00,2024-07-01 02:00:00,2024-06-30 23:58:00,2024-07-01 02:05:00,"
                "2024-06-30 23:59:00,116.60,40.08,35,10,0,180",
            ]
        ),
        encoding="utf-8",
    )
    july_csv = tmp_path / "M_adsb_data_2024-07.csv"
    july_csv.write_text(
        "\n".join(
            [
                header,
                # Arrival in July reports conflicting stand B2 and dst_runway 36L
                "CA1234,上海虹桥,北京首都,A320,B-1234,18L,36L,,B2,"
                "2024-06-30 22:00:00,2024-06-30 23:55:00,2024-06-30 22:05:00,2024-06-30 23:58:00,"
                "2024-07-01 00:02:00,116.61,40.08,35,15,0,180",
                # Departure in July reports conflicting stand D2 and org_runway 18L
                "CA5678,北京首都,上海虹桥,A320,B-5678,18L,36L,D2,,"
                "2024-06-30 23:55:00,2024-07-01 02:00:00,2024-06-30 23:58:00,2024-07-01 02:05:00,"
                "2024-07-01 00:02:00,116.61,40.08,35,12,0,180",
            ]
        ),
        encoding="utf-8",
    )

    for csv_path, month in ((june_csv, "2024-06"), (july_csv, "2024-07")):
        with duckdb.connect(":memory:") as con:
            con.execute(
                """
                CREATE TEMP TABLE airport_boundary AS
                SELECT 116.5 AS min_lon, 116.7 AS max_lon, 40.0 AS min_lat, 40.15 AS max_lat
                """
            )
            summary = ingest.build_surface_observations(con, csv_path, spatial_predicate="TRUE")
            ingest.verify_dominant_month(con, month)
            ingest._write_to_postgres(con, pg_dsn, month, csv_path, summary)

    with psycopg.connect(pg_dsn) as pg_con:
        rows = {
            row[0]: row[1:]
            for row in pg_con.execute(
                """
                SELECT movement, stand, runway, org_runway, dst_runway,
                       org_stand, dst_stand, conflict_fields
                FROM public.flights
                ORDER BY movement
                """
            ).fetchall()
        }
        issues = {
            row[0]: row[1]
            for row in pg_con.execute(
                "SELECT movement, reason FROM public.issues ORDER BY movement"
            ).fetchall()
        }

    assert rows["arrival"] == (
        None,
        None,
        "18L",
        None,
        None,
        None,
        {"stand": ["A1", "B2"], "runway": ["36L", "36R"]},
    )
    assert rows["departure"] == (
        None,
        None,
        None,
        "36L",
        None,
        None,
        {"stand": ["D1", "D2"], "runway": ["18L", "18R"]},
    )
    assert issues["arrival"] == "元数据冲突: dst_runway, dst_stand"
    assert issues["departure"] == "元数据冲突: org_runway, org_stand"


def test_ingest_records_any_metadata_conflict_in_issues_only(tmp_path: Path) -> None:
    import psycopg

    from tests.flight_database_fixture import reset_test_database

    dsn = reset_test_database()
    pg_dsn = ingest._normalize_psycopg_dsn(dsn)
    header = (
        "fnum,org_name,dst_name,r_type,a_num,org_runway,dst_runway,"
        "dep_stand_position,arr_stand_position,sche_dep,sche_arr,actual_dep,actual_arr,"
        "time_,lon,lat,height,speed,vspeed,angle"
    )
    csv_path = tmp_path / "M_adsb_data_2024-06.csv"
    csv_path.write_text(
        "\n".join(
            [
                header,
                "CA777,北京首都,上海虹桥,A320,B-1111,18L,36R,D1,A1,"
                "2024-06-15 08:00:00,2024-06-15 10:00:00,2024-06-15 08:05:00,2024-06-15 10:05:00,"
                "2024-06-15 08:06:00,116.60,40.08,35,10,0,180",
                "CA777,北京首都,上海虹桥,A321,B-2222,18L,36R,D1,A1,"
                "2024-06-15 08:00:00,2024-06-15 10:00:00,2024-06-15 08:05:00,2024-06-15 10:05:00,"
                "2024-06-15 08:07:00,116.61,40.08,35,10,0,180",
            ]
        ),
        encoding="utf-8",
    )
    with duckdb.connect(":memory:") as con:
        con.execute(
            "CREATE TEMP TABLE airport_boundary AS "
            "SELECT 116.5 AS min_lon, 116.7 AS max_lon, 40.0 AS min_lat, 40.15 AS max_lat"
        )
        summary = ingest.build_surface_observations(con, csv_path, spatial_predicate="TRUE")
        ingest.verify_dominant_month(con, "2024-06")
        ingest._write_to_postgres(con, pg_dsn, "2024-06", csv_path, summary)

    with psycopg.connect(pg_dsn) as pg_con:
        flight_row = pg_con.execute(
            "SELECT a_num, r_type, stand, runway, conflict_fields FROM public.flights"
        ).fetchone()
        issue_row = pg_con.execute(
            "SELECT movement, flight_id, reason, graph_id FROM public.issues"
        ).fetchone()

    assert flight_row == (None, None, "D1", "18L", {})
    assert issue_row is not None
    assert issue_row[0] == "departure"
    assert issue_row[1] == "CA777_20240615080500"
    assert issue_row[2] == "元数据冲突: a_num, r_type"
    assert issue_row[3] is None


def test_mixed_metadata_and_local_od_conflicts(tmp_path: Path) -> None:
    import psycopg

    from tests.flight_database_fixture import reset_test_database

    pg_dsn = ingest._normalize_psycopg_dsn(reset_test_database())
    # Only the local runway conflicts with history. Both stand candidates come
    # from the CSV, so the issue should name org_stand without repeating stand.
    with psycopg.connect(pg_dsn) as pg:
        pg.execute(
            "INSERT INTO public.flights (movement, flight_id, runway) "
            "VALUES ('departure', 'CA777_20240615080500', '18R')"
        )
    path = tmp_path / "mixed.csv"
    path.write_text(
        "fnum,org_name,dst_name,r_type,a_num,org_runway,dep_stand_position,"
        "sche_dep,sche_arr,actual_dep,actual_arr,time_,lon,lat,height,speed,vspeed,angle\n"
        "CA777,北京首都,上海虹桥,A320,B-1111,18L,D1,,2024-06-15 10:00:00,"
        "2024-06-15 08:05:00,,2024-06-15 08:06:00,116.60,40.08,35,10,0,180\n"
        "CA777,北京首都,上海虹桥,A321,B-2222,18L,D2,,2024-06-15 10:01:00,"
        "2024-06-15 08:05:00,,2024-06-15 08:07:00,116.61,40.08,35,10,0,180\n",
        encoding="utf-8",
    )
    with duckdb.connect() as con:
        con.execute(
            "CREATE TEMP TABLE airport_boundary AS SELECT "
            "116.5 AS min_lon, 116.7 AS max_lon, 40.0 AS min_lat, 40.15 AS max_lat"
        )
        summary = ingest.build_surface_observations(con, path, spatial_predicate="TRUE")
        ingest._write_to_postgres(con, pg_dsn, "2024-06", path, summary)

    with psycopg.connect(pg_dsn) as pg:
        assert pg.execute(
            "SELECT a_num, r_type, org_stand, sche_arr, stand, runway, org_runway, "
            "conflict_fields FROM public.flights"
        ).fetchall() == [
            (
                None,
                None,
                None,
                None,
                None,
                None,
                "18L",
                {"stand": ["D1", "D2"], "runway": ["18L", "18R"]},
            )
        ]
        assert pg.execute("SELECT reason FROM public.issues").fetchall() == [
            ("元数据冲突: a_num, r_type, org_stand, runway, sche_arr",)
        ]


def test_initial_prune_updates_observations_and_summaries_only() -> None:
    """Initialization only touches raw inputs, even if unrelated tables are populated."""
    import psycopg

    from tests.flight_database_fixture import reset_test_database

    dsn = reset_test_database()
    pg_dsn = ingest._normalize_psycopg_dsn(dsn)
    prune_sql = (REPO_ROOT / "sql" / "maintenance" / "prune_surface_observations.sql").read_text(
        encoding="utf-8"
    )

    with psycopg.connect(pg_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            # 1) Flight to be deleted (< 6 effective points after pruning)
            # 2) Flight modified by pruning (keeps >= 6 effective points)
            # 3) Flight untouched by pruning (>= 6 effective points, all valid)
            cur.execute(
                """
                INSERT INTO public.flights (
                    movement, flight_id, point_count, effective_point_count
                ) VALUES
                    ('arrival', 'DEL_1', 2, 2),
                    ('arrival', 'MOD_1', 7, 7),
                    ('departure', 'KEEP_1', 6, 6)
                RETURNING flight_id, flight_pk
                """
            )
            pks = dict(cur.fetchall())

            # DEL_1: 1 high-speed + 1 normal -> drops to 1 effective point -> deleted
            cur.execute(
                """
                INSERT INTO public.adsb_observations (
                    flight_pk, ts, rk, longitude, latitude, altitude, groundspeed
                ) VALUES
                    (%s, '2024-06-01T00:00:00Z', 0, 116.600, 40.080, 0, 50.0),
                    (%s, '2024-06-01T00:01:00Z', 1024, 116.601, 40.080, 0, 10.0)
                """,
                (pks["DEL_1"], pks["DEL_1"]),
            )
            # MOD_1: 6 valid + 1 high-speed observation -> stays with 6 effective points
            for idx in range(6):
                cur.execute(
                    """
                    INSERT INTO public.adsb_observations (
                        flight_pk, ts, rk, longitude, latitude, altitude, groundspeed
                    ) VALUES (%s, %s, %s, %s, 40.080, 0, 10.0)
                    """,
                    (pks["MOD_1"], f"2024-06-01T00:0{idx}:00Z", idx * 1024, 116.600 + idx * 0.001),
                )
            cur.execute(
                """
                INSERT INTO public.adsb_observations (
                    flight_pk, ts, rk, longitude, latitude, altitude, groundspeed
                ) VALUES (%s, '2024-06-01T00:09:00Z', 6144, 116.620, 40.080, 0, 60.0)
                """,
                (pks["MOD_1"],),
            )
            # KEEP_1: 6 valid observations
            for idx in range(6):
                cur.execute(
                    """
                    INSERT INTO public.adsb_observations (
                        flight_pk, ts, rk, longitude, latitude, altitude, groundspeed
                    ) VALUES (%s, %s, %s, %s, 40.090, 0, 10.0)
                    """,
                    (pks["KEEP_1"], f"2024-06-01T01:0{idx}:00Z", idx * 1024, 116.600 + idx * 0.001),
                )

            # Seed routes and match results across two graphs and match_issues for all three flights
            cur.execute(
                """
                INSERT INTO public.route_library (
                    route_id, graph_id, movement, stand_ref, runway_ref,
                    runway_interface_node, edges_json, edge_count, total_length_m, support_count
                ) VALUES
                    ('r-g1-arr', 'g1', 'arrival', '009', '01', '3', '[["1","2",0]]', 1, 10.0, 2),
                    ('r-g2-arr', 'g2', 'arrival', '009', '01', '3', '[["1","2",0]]', 1, 10.0, 1),
                    ('r-g1-dep', 'g1', 'departure', '009', '01', '3', '[["1","2",0]]', 1, 10.0, 1)
                """
            )
            cur.execute(
                """
                INSERT INTO public.flight_match_results
                    (graph_id, movement, flight_id, status, route_id)
                VALUES
                    ('g1', 'arrival', 'DEL_1', 'success', 'r-g1-arr'),
                    ('g2', 'arrival', 'DEL_1', 'success', 'r-g2-arr'),
                    ('g1', 'arrival', 'MOD_1', 'success', 'r-g1-arr'),
                    ('g2', 'arrival', 'MOD_1', 'failed', NULL),
                    ('g1', 'departure', 'KEEP_1', 'success', 'r-g1-dep')
                """
            )
            cur.execute(
                """
                INSERT INTO public.issues (movement, flight_id, reason, graph_id)
                VALUES
                    ('arrival', 'DEL_1', 'bad', 'g1'),
                    ('arrival', 'MOD_1', 'keep-issue', 'g1'),
                    ('departure', 'KEEP_1', 'untouched', 'g1')
                """
            )

            cur.execute(prune_sql)

            remaining_flights = cur.execute(
                "SELECT flight_id, point_count, effective_point_count "
                "FROM public.flights ORDER BY flight_id"
            ).fetchall()
            obs_counts = cur.execute(
                """
                SELECT f.flight_id,
                       COUNT(*) FILTER (WHERE NOT o.deleted)::INTEGER,
                       COUNT(*) FILTER (WHERE o.deleted)::INTEGER
                FROM public.flights f
                LEFT JOIN public.adsb_observations o ON o.flight_pk = f.flight_pk
                GROUP BY f.flight_id
                ORDER BY f.flight_id
                """
            ).fetchall()
            remaining_matches = cur.execute(
                "SELECT graph_id, flight_id "
                "FROM public.flight_match_results ORDER BY graph_id, flight_id"
            ).fetchall()
            remaining_issues = cur.execute(
                "SELECT flight_id FROM public.issues ORDER BY flight_id"
            ).fetchall()

    assert remaining_flights == [("DEL_1", 0, 0), ("KEEP_1", 6, 6), ("MOD_1", 6, 6)]
    assert obs_counts == [("DEL_1", 0, 2), ("KEEP_1", 6, 0), ("MOD_1", 6, 1)]
    assert remaining_matches == [
        ("g1", "DEL_1"), ("g1", "KEEP_1"), ("g1", "MOD_1"), ("g2", "DEL_1"), ("g2", "MOD_1")
    ]
    assert remaining_issues == [("DEL_1",), ("KEEP_1",), ("MOD_1",)]


def test_duckdb_and_api_normalization_agree_on_whitespace_and_case(tmp_path: Path) -> None:
    import networkx as nx
    from pydantic import ValidationError
    from pyproj import Proj
    from shapely.geometry import LineString

    from adsb_processing.airport_surface import AirportGraph, SourceEdge, load_graph, save_graph
    from adsb_processing.route_library.models import normalize_stand_ref
    from airport_workbench.graph.router import (
        CreateStandClusterRequest,
        RenameStandClusterRequest,
        UpdatedEdgeAttributes,
        UpdatedNodeAttributes,
    )
    from airport_workbench.routes.schemas import RouteSelectionRequest
    from airport_workbench.shared.identifiers import EdgeIdentity

    csv_path = tmp_path / "tabbed.csv"
    csv_path.write_text(
        "\n".join(
            [
                "fnum,org_name,dst_name,r_type,a_num,org_runway,dst_runway,"
                "dep_stand_position,arr_stand_position,"
                "sche_dep,sche_arr,actual_dep,actual_arr,time_,lon,lat,height,speed,vspeed,angle",
                "\tca999 ,上海虹桥,北京首都, a320\t,\tb-1234 , 01l , 36r\t,"
                "\ta12\t,\u3000\u00a0\u202fb05\u2009\u00a0\u3000,"
                "2024-06-15 08:00:00,2024-06-15 10:00:00,2024-06-15 08:05:00,2024-06-15 10:05:00,"
                "2024-06-15 10:06:00,116.60,40.07,35,10,0,180",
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
        ingest.build_surface_observations(con, csv_path, spatial_predicate="TRUE")
        row = con.execute(
            """
            SELECT number, flight_id, r_type, a_num, org_runway, dst_runway, org_stand, dst_stand
            FROM surface_obs
            """
        ).fetchone()

    assert row == ("CA999", "CA999_20240615100500", "A320", "B-1234", "01L", "36R", "A12", "B05")

    req = RouteSelectionRequest(
        stand_refs=["\u3000\u00a0b05\t", " \t "],
        runway_refs=[" 36r\t"],
    )
    assert req.stand_refs[0] == "B05" == normalize_stand_ref("\u3000\u00a0b05\t")
    assert req.runway_refs == ["36R"]
    # Explicit blank list stays non-empty [''] so router's `stand_refs or None` does not widen.
    assert RouteSelectionRequest(stand_refs=[" \t "]).stand_refs == [""]

    edge_update = UpdatedEdgeAttributes(
        expected_revision=0,
        edge=EdgeIdentity(u="1", v="2", key=0),
        attributes={"aeroway": " Parking_Position\t", "ref": "\ta12 ", "name": "  North  "},
    )
    assert edge_update.attributes == {
        "aeroway": "parking_position",
        "ref": "A12",
        "name": "North",
    }
    with pytest.raises(ValidationError):
        UpdatedEdgeAttributes(
            expected_revision=0,
            edge=EdgeIdentity(u="1", v="2", key=0),
            attributes={"aeroway": " bogus "},
        )
    with pytest.raises(ValidationError):
        UpdatedEdgeAttributes(
            expected_revision=0,
            edge=EdgeIdentity(u="1", v="2", key=0),
            attributes={"ref": ["a12"]},
        )

    node_update = UpdatedNodeAttributes(
        expected_revision=0,
        node="1",
        attributes={"name": "  North  "},
    )
    assert node_update.attributes["name"] == "North"
    assert (
        CreateStandClusterRequest(
            expected_revision=0,
            edges=[EdgeIdentity(u="1", v="2", key=0)],
            name="  Cluster A  ",
        ).name
        == "Cluster A"
    )
    assert RenameStandClusterRequest(expected_revision=0, c_id=1, name="  East ").name == "East"

    # Graph save -> load normalizes raw edge, node, and source_edge attributes and stand index.
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.59, 40.07), name="  N1  ")
    graph.add_node("2", pos=(116.595, 40.07))
    line = LineString([(116.59, 40.07), (116.595, 40.07)])
    graph.add_edge("1", "2", key=0, geometry=line, aeroway=" Parking_Position ", ref=" a12 ")
    source = SourceEdge(
        source_id="src-1",
        source_type="way",
        osm_node_ids=("1", "2"),
        geometry=line,
        attributes={"aeroway": " Parking_Position ", "ref": " a12 ", "name": "  S1  "},
    )
    ag = AirportGraph(graph, Proj("EPSG:32650"), source_edges={"src-1": source})
    graph_file = tmp_path / "normalized_graph.json"
    save_graph(ag, graph_file)
    reloaded = load_graph(graph_file)
    assert reloaded.graph.nodes["1"]["name"] == "N1"
    assert reloaded.graph.edges["1", "2", 0]["aeroway"] == "parking_position"
    assert reloaded.graph.edges["1", "2", 0]["ref"] == "A12"
    assert reloaded.source_edges["src-1"].attributes == {
        "aeroway": "parking_position",
        "ref": "A12",
        "name": "S1",
    }
    assert "A12" in reloaded.stand_to_edges


def test_duckdb_trim_set_matches_python_strip():
    import sys

    whitespace = {chr(i) for i in range(sys.maxunicode + 1) if chr(i).isspace()}
    assert set(ingest.TRIM_CHARS) == whitespace
    with duckdb.connect(":memory:") as con:
        values = [space + "a12" + space for space in whitespace]
        trimmed = con.execute(
            "SELECT trim(value, ?) FROM unnest(?::VARCHAR[]) AS t(value)",
            [ingest.TRIM_CHARS, values],
        ).fetchall()
    assert trimmed == [("a12",)] * len(values)


def test_add_observation_rk_migration_groups_same_coords_and_ignores_deleted() -> None:
    import psycopg

    from tests.flight_database_fixture import reset_test_database

    dsn = reset_test_database()
    pg_dsn = ingest._normalize_psycopg_dsn(dsn)
    migration_sql = (REPO_ROOT / "sql" / "maintenance" / "add_observation_rk.sql").read_text(
        encoding="utf-8"
    )

    with psycopg.connect(pg_dsn, autocommit=True) as con:
        with con.cursor() as cur:
            # Simulate a pre-migration database without rk column or new index.
            cur.execute("DROP INDEX IF EXISTS public.idx_adsb_observations_flight_rk")
            cur.execute(
                "ALTER TABLE public.adsb_observations "
                "DROP CONSTRAINT IF EXISTS chk_adsb_observations_rk_not_null"
            )
            cur.execute("ALTER TABLE public.adsb_observations DROP COLUMN IF EXISTS rk")
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_adsb_observations_flight_ts "
                "ON public.adsb_observations (flight_pk, ts) WHERE NOT deleted"
            )
            pk = cur.execute(
                """
                INSERT INTO public.flights (movement, flight_id, point_count, effective_point_count)
                VALUES ('departure', 'MIG_1', 4, 2)
                RETURNING flight_pk
                """
            ).fetchone()[0]
            # (116.50, 40.07) appears at t1, t2, and mis-timestamped t4; (116.51, 40.07) at t3;
            # plus one already-deleted observation that must keep rk IS NULL.
            cur.execute(
                """
                INSERT INTO public.adsb_observations (
                    flight_pk, ts, longitude, latitude, deleted
                ) VALUES
                    (%s, '2024-06-01T00:00:00Z', 116.50, 40.07, FALSE),
                    (%s, '2024-06-01T00:01:00Z', 116.50, 40.07, FALSE),
                    (%s, '2024-06-01T00:02:00Z', 116.51, 40.07, FALSE),
                    (%s, '2024-06-01T00:03:00Z', 116.50, 40.07, FALSE),
                    (%s, '2024-06-01T00:00:30Z', 116.52, 40.07, TRUE)
                """,
                (pk, pk, pk, pk, pk),
            )

            # Send VACUUM separately, as psql does. A multi-statement execute wraps it
            # in an implicit transaction even on an autocommit connection.
            migration, vacuum = migration_sql.rsplit("VACUUM ANALYZE", 1)

            def migrate() -> None:
                cur.execute(migration)
                cur.execute("VACUUM ANALYZE" + vacuum)

            # First run backfills rk; manual rk edits afterwards must survive a re-run.
            migrate()
            cur.execute(
                "UPDATE public.adsb_observations SET rk = -1024 "
                "WHERE flight_pk = %s AND longitude = 116.51 AND NOT deleted",
                (pk,),
            )
            migrate()
            assert cur.execute(
                "SELECT to_regclass('public.idx_adsb_observations_raw_flight_ts') IS NOT NULL"
            ).fetchone() == (True,)

            rows = cur.execute(
                """
                SELECT longitude, rk, deleted
                FROM public.adsb_observations
                WHERE flight_pk = %s
                ORDER BY deleted, rk, ts, observation_id
                """,
                (pk,),
            ).fetchall()
            assert rows == [
                (116.51, -1024, False),
                (116.50, 0, False),
                (116.50, 0, False),
                (116.50, 0, False),
                (116.52, None, True),
            ]
