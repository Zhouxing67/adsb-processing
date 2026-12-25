"""Read-only screening before any OD changes or re-matching."""

from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime
from math import isfinite

from airport_surface import AirportGraph, graph_id
from db import ConnectionProvider
from db.connection import TransactionConnection
from flight.observations import FlightObservationRepository
from flight.turnaround import XY, Event, Screening, Stop, TurnaroundConfig, screen_turnarounds
from flight.turnaround.reader import EventRow, read_events, shared_tracks
from flight.turnaround.shared import TrackRole, classify_tracks
from flight.turnaround.stops import StopConfig
from path_map import Matcher, match_batch
from path_map.quality.recovery import assess_recovery
from surface_enrichment.recovery.assessment import record_quality, review_tier

from .evidence import cluster_support, terminal_cluster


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


def stand_anchors(graph: AirportGraph) -> dict[str, XY]:
    """Use only stands with a single unambiguous dead end in the graph."""
    anchors: dict[str, XY] = {}
    for ref, edges in graph.stand_to_edges.items():
        ends = {n for edge in edges for n in edge[:2] if graph.graph.degree(n) == 1}
        if len(ends) != 1:
            continue
        pos = graph.graph.nodes[ends.pop()].get("pos")
        if pos is not None:
            xy = graph.project.transform(*pos[:2])
            if all(map(isfinite, xy)):
                anchors[ref] = xy
    return anchors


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


def replay_supported_arrivals(
    observations: FlightObservationRepository,
    matcher: Matcher,
    preview: Preview,
    *,
    diagnostics: Counter[str] | None = None,
    near_transition: Counter[str] | None = None,
    review_candidates: dict[str, str] | None = None,
) -> Counter[str]:
    """Compare original and proposed stands on identical, in-memory matcher inputs."""
    if graph_id(matcher.airport_graph) != preview.graph_id:
        raise ValueError("preview and matcher must use the same graph")
    proposals = {
        preview.flight_ids[p.arrival_pk]: p.stand_candidate
        for p in preview.screening.pairs
        if p.candidate_for == p.arrival_pk
        and p.reason == "target_supported"
        and preview.events[p.arrival_pk].missing_od
        and p.stand_candidate
    }
    counts: Counter[str] = Counter()
    anchors = stand_anchors(matcher.airport_graph)
    ids = list(proposals)
    for start in range(0, len(ids), 500):
        batch = ids[start : start + 500]
        flights = observations.flights_batch("arrival", batch)
        timed = observations.chronological_flights_batch("arrival", batch)
        for key in batch:
            flight = flights.get(key)
            if flight is None or flight.stand or flight.od_error:
                counts["skipped_changed_input"] += 1
                continue
            candidate = replace(flight, stand=proposals[key])
            before, after = match_batch(matcher, [(key, flight), (key, candidate)])
            if before.failure_type != "missing_od":
                counts["baseline_changed"] += 1
            elif after.failure_type:
                counts[after.failure_type] += 1
            else:
                quality = assess_recovery(
                    after,
                    timed.get(key),
                    movement="arrival",
                    expected_stand=proposals[key],
                    expected_runway=(flight.runway or "").strip() or None,
                )
                if diagnostics is not None:
                    record_quality(diagnostics, quality)
                if (near_transition is not None or review_candidates is not None) and key in timed:
                    config = preview.stop_config or StopConfig(max_speed_kt=preview.config.slow_kt)
                    cluster = terminal_cluster(timed[key], matcher.airport_graph, config)
                    if (
                        cluster_support(
                            cluster,
                            proposals[key],
                            anchors,
                            near_m=preview.config.near_m,
                            margin_m=preview.config.anchor_margin_m,
                        )
                        == "near_transition"
                    ):
                        if near_transition is not None:
                            record_quality(near_transition, quality)
                        if review_candidates is not None and review_tier(quality) in (
                            "constraint_only_warning",
                            "no_flags",
                        ):
                            review_candidates[key] = proposals[key]
                if "stand_mismatch" in quality.blockers:
                    counts["different_stand"] += 1
                elif "missing_expected_runway" in quality.blockers:
                    counts["missing_expected_runway"] += 1
                elif quality.direction == "unknown":
                    counts["unresolved_path_od"] += 1
                else:
                    counts[quality.stage or "unknown_stage"] += 1
    return counts
