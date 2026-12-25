"""Read-only screening before any OD changes or re-matching."""

from dataclasses import dataclass, field, replace
from datetime import datetime
from math import isfinite

from airport_surface import AirportGraph, graph_id
from db import ConnectionProvider
from db.connection import TransactionConnection
from flight.observations import FlightObservationRepository
from flight.turnaround import Event, Screening, Stop, TurnaroundConfig, screen_turnarounds
from flight.turnaround.reader import EventRow, read_events, shared_tracks
from flight.turnaround.shared import TrackRole, classify_tracks
from flight.turnaround.stops import StopConfig
from surface_enrichment.shared.geometry import stand_anchors

from .evidence import terminal_cluster


@dataclass(slots=True)
class Preview:
    graph_id: str
    events: dict[int, Event]
    flight_ids: dict[int, str]
    shared: dict[int, TrackRole]
    screening: Screening
    source_times: dict[int, datetime] = field(default_factory=dict)
    airport: str = ""
    config: TurnaroundConfig = TurnaroundConfig()
    stop_config: StopConfig | None = None


def _event(row: EventRow, graph: AirportGraph, config: TurnaroundConfig) -> Event:
    stop = None
    if (
        row.ts is not None
        and row.longitude is not None
        and row.latitude is not None
        and row.speed_kt is not None
        and 0 <= row.speed_kt <= config.slow_kt
    ):
        xy = graph.project.transform(row.longitude, row.latitude)
        if all(map(isfinite, xy)):
            stop = Stop(row.ts, xy, row.speed_kt)
    return Event(
        row.pk,
        row.registration,
        row.movement,
        row.event_time,
        row.stand,
        stop,
        row.protected,
        row.missing_od,
        row.runway_end_time,
    )


def _attach_clusters(
    observations: FlightObservationRepository,
    graph: AirportGraph,
    events: dict[int, Event],
    flight_ids: dict[int, str],
    config: StopConfig,
) -> None:
    # A terminal cluster must include the same low-speed fix as the baseline.
    for movement in ("arrival", "departure"):
        keys = [pk for pk, e in events.items() if e.movement == movement and e.stop is not None]
        for start in range(0, len(keys), 500):
            batch = keys[start : start + 500]
            flights = observations.chronological_flights_batch(
                movement, [flight_ids[pk] for pk in batch]
            )
            for pk in batch:
                event = events[pk]
                assert event.stop is not None
                cluster = terminal_cluster(flights[flight_ids[pk]], graph, config)
                if cluster is not None:
                    events[pk] = replace(event, stop=replace(event.stop, cluster=cluster))


def preview_turnarounds(
    database: ConnectionProvider,
    graph: AirportGraph,
    airport: str,
    config: TurnaroundConfig = TurnaroundConfig(),
    *,
    stop_config: StopConfig | None = None,
) -> Preview:
    if not airport.strip():
        raise ValueError("airport name is required")
    if stop_config and stop_config.max_speed_kt != config.slow_kt:
        raise ValueError("endpoint and cluster speed limits must agree")
    identity = graph_id(graph)
    with database.session() as session:
        session.connection(
            execution_options={
                "isolation_level": "REPEATABLE READ",
                "postgresql_readonly": True,
            }
        )
        source_times: dict[int, datetime] = {}
        events: dict[int, Event] = {}
        flight_ids: dict[int, str] = {}
        for row in read_events(session, airport, identity):
            events[row.pk] = _event(row, graph, config)
            flight_ids[row.pk] = row.flight_id
            source_times[row.pk] = row.updated_at
        shared = classify_tracks(events, shared_tracks(session, airport, config), config)
        if stop_config is not None:
            _attach_clusters(
                FlightObservationRepository(TransactionConnection(session)),
                graph,
                events,
                flight_ids,
                stop_config,
            )
    if not events:
        raise ValueError(f"No events for airport {airport!r}")
    screening = screen_turnarounds(
        events.values(), stand_anchors(graph), shared=shared, config=config
    )
    return Preview(
        identity, events, flight_ids, shared, screening, source_times, airport, config, stop_config
    )
