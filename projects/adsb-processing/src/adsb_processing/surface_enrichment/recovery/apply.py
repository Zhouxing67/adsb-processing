"""Apply an explicit approved OD only after reproducing and rematching a missing-OD failure."""

from dataclasses import asdict, replace
from itertools import groupby

from adsb_processing.airport_surface import graph_id
from adsb_processing.airport_surface.runway.direction import build_runway_axes
from adsb_processing.airport_surface.runway.segments import runway_segments
from adsb_processing.db import ConnectionProvider
from adsb_processing.flight.keys import database_flight_key
from adsb_processing.flight.match_results import FlightMatchResultRepository
from adsb_processing.flight.observations import FlightObservationRepository
from adsb_processing.flight.recovery.runway_reader import deleted_runway_rows
from adsb_processing.flight.recovery.store import Approval, reviewed_change
from adsb_processing.match_pipeline.writer import MatchResultWriter
from adsb_processing.path_map import Matcher, match_batch
from adsb_processing.path_map.quality.recovery import RecoveryQuality, assess_recovery

from .assessment import review_tier
from .evidence import audit_direction, project_fix, segment_candidate


def check_runway(database: ConnectionProvider, matcher: Matcher, request: Approval) -> None:
    graph = matcher.airport_graph
    axes = tuple(build_runway_axes(graph).values())
    with database.session() as session:
        rows = list(deleted_runway_rows(session, request.airport, pk=request.pk))
    if not rows:
        raise ValueError("missing runway evidence")
    runs = []
    fixes = []
    for _, block in groupby(rows, key=lambda p: p.block):
        points = [project_fix(graph.metric, r) for r in block if r.timestamp is not None]
        fixes.extend(points)
        runs.extend(runway_segments(axes, points))
    ref, state = audit_direction(axes, fixes, rows[0])
    candidate, _ = segment_candidate(runs, rows[0])
    if state != "consistent" or candidate != request.value or ref != candidate:
        raise ValueError("runway evidence does not support correction")


def apply_review(
    database: ConnectionProvider, matcher: Matcher, request: Approval, *, write: bool = False
) -> RecoveryQuality:
    graph = matcher.airport_graph
    if graph_id(graph) != request.graph_id:
        raise ValueError("graph changed")
    with reviewed_change(database, request, write=write) as (tx, row):
        if request.field == "runway":
            check_runway(tx, matcher, request)
        key = row.flight_id
        if row.movement not in ("arrival", "departure"):
            raise ValueError("invalid direction")
        movement = "arrival" if row.movement == "arrival" else "departure"
        repo = FlightObservationRepository(tx)
        original = repo.match_tracks_batch(movement, [key]).get(key)
        timed = repo.chronological_flights_batch(movement, [key]).get(key)
        if not original or not timed or original.od_error:
            raise ValueError("unavailable observations")
        proposed = (
            replace(original, stand=request.value)
            if request.field == "stand"
            else replace(original, runway=request.value)
        )
        if not proposed.stand or not proposed.runway:
            raise ValueError("incomplete OD")
        before, after = match_batch(matcher, [(key, original), (key, proposed)])
        if before.failure_type != "missing_od" or after.failure_type:
            raise ValueError("failed to reproduce and recover missing OD")
        quality = assess_recovery(
            after,
            timed,
            movement=movement,
            expected_stand=proposed.stand,
            expected_runway=proposed.runway,
        )
        if write:
            if review_tier(quality) not in ("no_flags", "constraint_only_warning"):
                raise ValueError("quality review blocked OD update")
            results = FlightMatchResultRepository(tx)
            writer = MatchResultWriter(
                graph, request.graph_id, results, config=asdict(matcher.config)
            )
            item = writer.build_from_outcome(movement, key, after)
            writer.write_batch([item])
            identity = database_flight_key(movement, key)
            stored = results.get_by_keys(request.graph_id, [identity]).get(identity)
            if (
                not stored
                or stored.status != "success"
                or not stored.route_id
                or stored.route_id != item.record.route_id
            ):
                raise RuntimeError("replacement verification failed")
        return quality
