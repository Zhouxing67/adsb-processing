"""Capture the flight population and its provenance in one PostgreSQL snapshot."""

import re
from dataclasses import dataclass
from datetime import UTC
from pathlib import PureWindowsPath
from zoneinfo import ZoneInfo

import pyarrow as pa
from sqlalchemy import text
from sqlalchemy.orm import Session

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.db import PostgresConnection
from research_data import FLIGHTS_SCHEMA, TIMING_EVENTS_SCHEMA
from research_data.manifest import Airport, IngestBatch, Source, SurfaceBuild

from .flights import flight_record
from .timings import timing_records


@dataclass(frozen=True, slots=True)
class FlightSnapshot:
    airport: Airport
    source: Source
    surface_build: SurfaceBuild | None
    flights: pa.Table
    timing_events: pa.Table


_SCOPE = "CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END = :airport"
_FLIGHTS = text(f"""
    SELECT f.movement, f.flight_id, f.source_month, f.number AS flight_number,
           f.a_num AS registration, f.r_type AS aircraft_type,
           f.org_name AS origin_name, f.dst_name AS destination_name,
           f.sche_arr AS scheduled_arrival_at, f.sche_dep AS scheduled_departure_at,
           f.actual_arr AS reported_arrival_at, f.actual_dep AS reported_departure_at,
           f.runway, f.stand, f.conflict_fields, f.od_review,
           f.point_count AS observation_count,
           f.effective_point_count AS effective_observation_count,
           f.start_time AS track_start_at, f.end_time AS track_end_at,
           f.updated_at AS source_updated_at,
           p.track_role, p.screening_graph_id,
           p.screening_updated_at AS screening_source_updated_at,
           p.screening_computed_at, p.aldt, p.runway_exit, p.aibt, p.aobt, p.runway_entry, p.atot,
           p.taxi_in_s, p.taxi_out_s, p.surface_taxi_s, p.runway_occupancy_s,
           p.sample_tier, p.block_source_tier, p.uses_post_hoc_track, p.uses_paired_turnaround,
           p.timing_evidence, p.timing_graph_id, p.timing_updated_at AS timing_source_updated_at,
           p.timing_computed_at, p.timing_graph_id = :graph AS timing_graph_matches,
           p.timing_updated_at = f.updated_at AS timing_source_matches
    FROM public.flights f
    LEFT JOIN public.flight_surface_profiles p ON p.flight_pk = f.flight_pk
    WHERE {_SCOPE}
    ORDER BY f.movement COLLATE "C", f.flight_id COLLATE "C"
""")


def _build(session: Session, airport: Airport) -> SurfaceBuild | None:
    row = session.execute(
        text("""
        SELECT airport, reference_algorithm, inference_algorithm, stale, stale_reason,
               inference_released
        FROM public.surface_builds WHERE graph_id=:graph
    """),
        {"graph": airport["graph_id"]},
    ).one_or_none()
    if row is None:
        return None
    if row.airport != airport["name"]:
        raise ValueError(
            f"Airport mismatch for {airport['icao']} graph: "
            f"expected {row.airport!r}, received {airport['name']!r}"
        )
    return SurfaceBuild(
        reference_algorithm=row.reference_algorithm,
        inference_algorithm=row.inference_algorithm,
        stale=row.stale,
        stale_reason=row.stale_reason,
        inference_released=row.inference_released,
    )


def _batches(session: Session, name: str) -> list[IngestBatch]:
    rows = session.execute(
        text(f"""
        SELECT b.source_month, b.source_file, b.imported_at
        FROM public.ingest_batches b
        WHERE EXISTS (SELECT 1 FROM public.flights f
                      WHERE {_SCOPE} AND f.source_month=b.source_month)
        ORDER BY b.source_month
    """),
        {"airport": name},
    )
    return [
        IngestBatch(
            source_month=row.source_month,
            source_file=PureWindowsPath(row.source_file).name,
            imported_at=row.imported_at.astimezone(UTC).isoformat(),
        )
        for row in rows
    ]


def _read_flights(session: Session, airport: Airport, batch_size: int) -> tuple[pa.Table, pa.Table]:
    params = {"airport": airport["name"], "graph": airport["graph_id"]}
    batches: list[pa.RecordBatch] = []
    event_batches: list[pa.RecordBatch] = []
    with session.execute(_FLIGHTS, params, execution_options={"yield_per": batch_size}) as result:
        for rows in result.mappings().partitions(batch_size):
            records = []
            events = []
            for row in rows:
                flight = flight_record(dict(row), airport["icao"])
                records.append(flight)
                events.extend(timing_records(flight, row["timing_evidence"] or {}))
            if records[0].keys() != set(FLIGHTS_SCHEMA.names):
                raise ValueError("Flight projection differs from research schema")
            batches.append(pa.RecordBatch.from_pylist(records, schema=FLIGHTS_SCHEMA))
            event_batches.append(pa.RecordBatch.from_pylist(events, schema=TIMING_EVENTS_SCHEMA))
    return (
        pa.Table.from_batches(batches, schema=FLIGHTS_SCHEMA),
        pa.Table.from_batches(event_batches, schema=TIMING_EVENTS_SCHEMA),
    )


def read_flight_snapshot(
    database: PostgresConnection,
    graph: AirportGraph,
    *,
    airport_name: str,
    timezone: str,
    batch_size: int = 4096,
) -> FlightSnapshot:
    """Use the source airport name for population selection and graph ICAO for keys."""
    if batch_size < 1 or not airport_name.strip():
        raise ValueError("Expected a positive batch size and a nonempty airport name")
    if not re.fullmatch("[A-Z]{4}", graph.metadata.airport):
        raise ValueError("Graph must identify an ICAO airport")
    airport = Airport(
        icao=graph.metadata.airport,
        name=airport_name,
        timezone=ZoneInfo(timezone).key,
        graph_id=graph_id(graph),
    )
    with database.session() as session:
        session.connection(
            execution_options={
                "isolation_level": "REPEATABLE READ",
                "postgresql_readonly": True,
            }
        )
        captured, count = session.execute(
            text(f"""
            SELECT transaction_timestamp(), count(*) FROM public.flights f WHERE {_SCOPE}
        """),
            {"airport": airport_name},
        ).one()
        source = Source(
            snapshot_at=captured.astimezone(UTC).isoformat(),
            selection="all_airport_flights",
            ingest_batches=_batches(session, airport_name),
        )
        build = _build(session, airport)
        flights, events = _read_flights(session, airport, batch_size)
        if len(flights) != count:
            raise ValueError(f"Expected {count} flights, read {len(flights)}")
    return FlightSnapshot(airport, source, build, flights, events)
