"""Read-only acceptance checks independent of research_export and its SQL mappings."""

import argparse
import json
from collections import Counter
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
from sqlalchemy import text

from adsb_cli.settings import load_settings
from adsb_processing.db import PostgresConnection
from research_data import ResearchDataset, open_dataset

# A separate projection of the production facts, ordered identically to the local query.
_SOURCE = text("""
    SELECT f.movement, f.flight_id, f.updated_at, p.timing_computed_at,
           p.taxi_in_s, p.taxi_out_s, p.surface_taxi_s, p.runway_occupancy_s,
           p.sample_tier, p.block_source_tier, p.aldt, p.runway_exit, p.aibt,
           p.aobt, p.runway_entry, p.atot, p.timing_evidence
    FROM public.flights f LEFT JOIN public.flight_surface_profiles p USING (flight_pk)
    WHERE (f.movement='arrival' AND f.dst_name=:airport)
       OR (f.movement='departure' AND f.org_name=:airport)
    ORDER BY f.movement COLLATE "C", f.flight_id COLLATE "C"
""")
_LOCAL = """
    SELECT movement, flight_id, source_updated_at, timing_computed_at,
           taxi_in_s, taxi_out_s, surface_taxi_s, runway_occupancy_s,
           sample_tier, block_source_tier, aldt, runway_exit, aibt, aobt, runway_entry, atot,
           e.event, event_at, evidence_present, source, method, confidence,
           lower_at, upper_at, reasons
    FROM flights JOIN events e USING (flight_key)
    ORDER BY movement, flight_id, e.event
"""


def _rows(db: duckdb.DuckDBPyConnection) -> Iterator[tuple[Any, ...]]:
    db.execute(_LOCAL)
    while rows := db.fetchmany(8192):
        yield from rows


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None


def compare_source(db: duckdb.DuckDBPyConnection, airport: str) -> dict[str, int]:
    postgres = PostgresConnection(load_settings().database.dsn)
    local = _rows(db)
    stats: Counter[str] = Counter(
        flights=0, events=0, changed_versions=0, different_flight_values=0, different_events=0
    )
    try:
        with postgres.session() as session:
            session.connection(
                execution_options={
                    "isolation_level": "REPEATABLE READ",
                    "postgresql_readonly": True,
                }
            )
            with session.execute(
                _SOURCE, {"airport": airport}, execution_options={"yield_per": 4096}
            ) as result:
                for row in result:
                    stats["flights"] += 1
                    raw = row.timing_evidence or {}
                    for i in range(3):
                        record = next(local, None)
                        if record is None or record[:2] != tuple(row[:2]):
                            raise ValueError("Flight population differs from database")
                        if i == 0:
                            if record[2:4] != tuple(row[2:4]):
                                stats["changed_versions"] += 1
                            if record[4:16] != tuple(row[4:16]):
                                stats["different_flight_values"] += 1
                        name = record[16]
                        detail = raw.get(name)
                        fields = detail or {}
                        expected = (
                            row._mapping[name],
                            detail is not None,
                            fields.get("source"),
                            fields.get("method"),
                            fields.get("confidence"),
                            _time(fields.get("lower")),
                            _time(fields.get("upper")),
                            fields.get("reasons"),
                        )
                        stats["events"] += 1
                        if record[17:] != expected:
                            stats["different_events"] += 1
                if next(local, None) is not None:
                    raise ValueError("Extra flights in snapshot")
    finally:
        postgres.close()
    return dict(stats)


def _records(result: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    names = [item[0] for item in result.description]
    return [dict(zip(names, row, strict=True)) for row in result.fetchall()]


def durations(db: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    result = db.execute("""
        SELECT movement, metric, count(*) AS applicable, count(seconds) AS present,
               count(*) FILTER (WHERE seconds IS NULL AND expected IS NULL) AS missing,
               count(*) FILTER (WHERE seconds IS NULL AND expected IS NOT NULL
                   AND suppressed) AS withdrawn,
               count(*) FILTER (WHERE seconds IS DISTINCT FROM expected
                   AND NOT (seconds IS NULL AND suppressed)) AS mismatches
        FROM flights, LATERAL (VALUES
            ('arrival','taxi_in_s',taxi_in_s,aibt-aldt),
            ('departure','taxi_out_s',taxi_out_s,atot-aobt),
            ('arrival','surface_taxi_s',surface_taxi_s,aibt-runway_exit),
            ('departure','surface_taxi_s',surface_taxi_s,runway_entry-aobt),
            ('arrival','runway_occupancy_s',runway_occupancy_s,runway_exit-aldt),
            ('departure','runway_occupancy_s',runway_occupancy_s,atot-runway_entry)
        ) AS v(direction, metric, seconds, elapsed),
        LATERAL (SELECT epoch_us(elapsed) / 1000000.0 AS expected,
            metric <> 'runway_occupancy_s' AND coalesce(
                list_contains(timing_reasons,'turnaround_inversion'),false) AS suppressed)
        WHERE movement = direction GROUP BY ALL ORDER BY 1,2
    """)
    return _records(result)


def audit(dataset: ResearchDataset, *, live: bool) -> dict[str, Any]:
    dataset.validate()
    info = dataset.metadata
    with duckdb.connect(config={"threads": 4}) as db:
        db.execute("SET TimeZone='UTC'")
        db.register("flights", dataset.flights())
        db.register("events", dataset.evidence().timing_events())
        report: dict[str, Any] = {
            "dataset_id": info["dataset_id"],
            "durations": durations(db),
            "tiers": _records(
                db.execute("""
                SELECT movement,sample_tier,count(*) AS flights
                FROM flights GROUP BY ALL ORDER BY 1,2
            """)
            ),
            "sources": _records(
                db.execute("""
                SELECT event,source,count(*) AS events FROM events GROUP BY ALL ORDER BY 1,2
            """)
            ),
            "arrival_labels": _records(
                db.execute("""
                SELECT aldt_source,aibt_source,count(*) AS flights,count(taxi_in_s) AS labels
                FROM flights WHERE movement='arrival' GROUP BY ALL ORDER BY 1,2
            """)
            ),
            "coverage": _records(
                db.execute("""
                SELECT movement,source_month,count(*) AS flights,
                       count(taxi_in_s) AS taxi_in,count(taxi_out_s) AS taxi_out,
                       count(*) FILTER(WHERE effective_observation_count>0) AS with_track,
                       count(*) FILTER(WHERE stand IS NOT NULL AND runway IS NOT NULL) AS with_od
                FROM flights GROUP BY ALL ORDER BY 1,2
            """)
            ),
        }
        if live:
            report["database"] = compare_source(db, info["airport"]["name"])
        return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--live", action="store_true", help="Compare to configured PostgreSQL")
    parser.add_argument("--repeat", type=Path, help="Check byte reproducibility of a second export")
    args = parser.parse_args()
    dataset = open_dataset(args.dataset)
    report = audit(dataset, live=args.live)
    if args.repeat:
        repeat = open_dataset(args.repeat)
        repeat.validate()
        left, right = dataset.metadata, repeat.metadata
        report["repeat_id"] = right["dataset_id"]
        report["repeat_matches"] = (
            left["dataset_id"] != right["dataset_id"]
            and all(
                left[key] == right[key]
                for key in (
                    "schema_version",
                    "airport",
                    "tables",
                    "quality_summary",
                    "surface_build",
                    "warnings",
                )
            )
            and left["source"]["ingest_batches"] == right["source"]["ingest_batches"]
        )
    print(json.dumps(report, indent=2))
    differences = any(
        count
        for key, count in report.get("database", {}).items()
        if key not in {"flights", "events"}
    )
    if (
        differences
        or any(row["mismatches"] for row in report["durations"])
        or not report.get("repeat_matches", True)
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
