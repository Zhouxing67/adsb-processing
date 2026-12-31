"""Read-only screening before any OD changes or re-matching."""

from dataclasses import dataclass, field, replace
from datetime import datetime
from math import isfinite

from sqlalchemy.orm import Session

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.db import ConnectionProvider
from adsb_processing.flight.observations import time_tracks
from adsb_processing.flight.turnaround import (
    BlockEvidence,
    Event,
    Screening,
    Stop,
    TurnaroundConfig,
    screen_turnarounds,
)
from adsb_processing.flight.turnaround.reader import EventRow, read_events, shared_tracks
from adsb_processing.flight.turnaround.shared import TrackRole, classify_tracks
from adsb_processing.flight.turnaround.stops import StopConfig
from adsb_processing.surface_enrichment.shared.ground import ground_points, project_ground_points
from adsb_processing.surface_enrichment.shared.performance import StageTimer
from adsb_processing.utils.projection import MetricProjection

from .adapter import ProjectedAnchors, block_evidence, stand_rule
from .evidence import cluster_from_fixes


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
    masked_blocks: dict[int, BlockEvidence] = field(default_factory=dict)


def _event(row: EventRow, metric: MetricProjection, config: TurnaroundConfig) -> Event:
    stop = None
    if (
        row.ts is not None
        and row.longitude is not None
        and row.latitude is not None
        and row.speed_kt is not None
        and 0 <= row.speed_kt <= config.slow_kt
    ):
        xy = metric.project(row.longitude, row.latitude)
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


def preview_turnarounds(
    database: ConnectionProvider,
    graph: AirportGraph,
    airport: str,
    config: TurnaroundConfig = TurnaroundConfig(),
    *,
    stop_config: StopConfig | None = None,
    mask_arrivals: bool = False,
) -> Preview:
    with database.session() as session:
        session.connection(
            execution_options={
                "isolation_level": "REPEATABLE READ",
                "postgresql_readonly": True,
            }
        )
        return screen_snapshot(
            session, graph, airport, config, stop_config=stop_config, mask_arrivals=mask_arrivals
        )


def screen_snapshot(
    session: Session,
    graph: AirportGraph,
    airport: str,
    config: TurnaroundConfig,
    *,
    stop_config: StopConfig | None,
    mask_arrivals: bool = False,
) -> Preview:
    """Read one repeatable snapshot, optionally shared with the timing build."""
    if not airport.strip():
        raise ValueError("airport name is required")
    if stop_config and stop_config.max_speed_kt != config.slow_kt:
        raise ValueError("endpoint and cluster speed limits must agree")
    timer = StageTimer("screening")
    identity = graph_id(graph)
    source_times: dict[int, datetime] = {}
    events: dict[int, Event] = {}
    flight_ids: dict[int, str] = {}
    for row in read_events(session, airport, identity):
        events[row.pk] = _event(row, graph.metric, config)
        flight_ids[row.pk] = row.flight_id
        source_times[row.pk] = row.updated_at
    timer.mark("events")
    shared = classify_tracks(events, shared_tracks(session, airport, config), config)
    timer.mark("overlaps")
    anchors = ProjectedAnchors(stand_anchors(graph))
    masked_blocks: dict[int, BlockEvidence] = {}
    eligible = events.keys() - shared.keys()
    track_keys = eligible.copy()
    if stop_config:
        track_keys.update(pk for pk in shared if events[pk].stop is not None)
    for pk, fixes in time_tracks(session, airport, track_keys, active_only=False):
        event = events[pk]
        projected = None
        if stop_config and event.stop is not None:
            # Both consumers exclude deleted fixes. Cluster detection still sees active
            # ties and moving points that PEK ground filtering may later discard.
            fixes = [p for p in fixes if not p.deleted]
            projected = graph.metric.project_points(fixes)
            cluster = cluster_from_fixes(fixes, event.movement, projected, stop_config)
            if cluster is not None:
                event = replace(event, stop=replace(event.stop, cluster=cluster))
                events[pk] = event
        if pk in shared:
            continue
        ground = (
            ground_points(fixes, projected)
            if projected is not None
            else project_ground_points(fixes, graph.metric)
        )
        if mask_arrivals and event.movement == "arrival" and event.stand:
            masked_blocks[pk] = block_evidence(replace(event, stand=None), ground, anchors)
        events[pk] = replace(event, block=block_evidence(event, ground, anchors))
    for pk in eligible:
        if events[pk].block is None:
            events[pk] = replace(events[pk], block=BlockEvidence(None, "missing", None, None))
    timer.mark("tracks_and_clusters")
    if not events:
        raise ValueError(f"No events for airport {airport!r}")
    screening = screen_turnarounds(
        events.values(), anchors, shared=shared, config=config, stand_rule=stand_rule
    )
    timer.mark("pairs")
    return Preview(
        identity,
        events,
        flight_ids,
        shared,
        screening,
        source_times,
        airport,
        config,
        stop_config,
        masked_blocks,
    )
