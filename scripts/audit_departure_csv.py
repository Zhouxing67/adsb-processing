"""Compare PEK departure endpoints with one original monthly CSV, including shared flights."""

import argparse
import json
from pathlib import Path

import duckdb
from sqlalchemy import text

from adsb_cli.settings import load_settings
from adsb_processing.db import PostgresConnection


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("month")
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    db = PostgresConnection(load_settings().database.dsn)
    try:
        with db.session() as session:
            rows = session.execute(
                text("""
                SELECT flight_id, min(f.actual_dep AT TIME ZONE 'Asia/Shanghai'),
                       min(o.ts AT TIME ZONE 'Asia/Shanghai'),
                       min(o.ts AT TIME ZONE 'Asia/Shanghai') FILTER (WHERE NOT deleted),
                       min(o.ts AT TIME ZONE 'Asia/Shanghai') FILTER (WHERE groundspeed<=2)
                FROM public.flights f JOIN public.adsb_observations o USING(flight_pk)
                WHERE movement='departure' AND org_name='北京首都' AND f.source_month=:month
                GROUP BY flight_id
                """),
                {"month": args.month},
            ).all()
    finally:
        db.close()
    if not rows:
        raise ValueError("No departures for this month")
    with duckdb.connect() as con:
        con.execute(
            "CREATE TEMP TABLE obs(id VARCHAR, dep TIMESTAMP, db_start TIMESTAMP, "
            "active TIMESTAMP, slow TIMESTAMP)"
        )
        con.executemany("INSERT INTO obs VALUES (?,?,?,?,?)", [tuple(r) for r in rows])
        result = con.execute(
            """
            WITH p AS (
                SELECT trim(fnum)||'_'||strftime(try_cast(actual_dep AS TIMESTAMP),
                       '%Y%m%d%H%M%S') AS id, try_cast(time_ AS TIMESTAMP) AS t,
                       try_cast(speed AS DOUBLE)*0.54 AS v
                FROM read_csv(?, all_varchar=true, ignore_errors=true, strict_mode=false)
                WHERE org_name='北京首都' AND dst_name IS DISTINCT FROM '北京首都'
            ), raw AS (
                SELECT id, min(t) AS raw_start,
                       min(t) FILTER (WHERE v BETWEEN 0 AND 2) AS raw_slow
                FROM p GROUP BY id
            )
            SELECT count(*) AS flights, count(raw_start) AS matched,
                   countif(raw_start=db_start) AS same_start,
                   countif(raw_start<db_start) AS earlier_csv,
                   countif(raw_start>db_start) AS later_csv,
                   countif(raw_start=raw_slow) AS slow_start,
                   countif(raw_slow<db_start) AS slow_before_db,
                   countif(raw_slow IS NOT NULL AND slow IS NULL) AS slow_only_csv,
                   countif(raw_slow<=dep AND slow IS NULL) AS slow_only_before_dep,
                   countif(raw_slow>dep+INTERVAL '30 minutes' AND slow IS NULL) AS slow_only_late,
                   countif(raw_slow<active) AS slow_before_active,
                   countif(raw_slow IS NOT NULL AND active IS NULL) AS slow_no_active
            FROM obs LEFT JOIN raw USING(id)
            """,
            [str(args.csv)],
        )
        row = result.fetchone()
        assert row is not None
        print(json.dumps(dict(zip((c[0] for c in result.description), row, strict=True))))


if __name__ == "__main__":
    main()
