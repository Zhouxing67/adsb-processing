"""End-to-end rehearsal for an isolated database. Always roll back the correction."""

from dataclasses import asdict, replace

from adsb_processing.airport_surface import graph_id
from adsb_processing.db import ConnectionProvider
from adsb_processing.flight.keys import database_flight_key
from adsb_processing.flight.match_results import FlightMatchResultRepository
from adsb_processing.flight.observations import FlightObservationRepository
from adsb_processing.flight.recovery.rehearsal import rehearse_stand
from adsb_processing.flight.turnaround.store import StandReview
from adsb_processing.match_pipeline.writer import MatchResultWriter
from adsb_processing.path_map import Matcher, match_batch
from adsb_processing.path_map.quality.recovery import RecoveryQuality, assess_recovery

from .assessment import review_tier


def rehearse_recovery(
    database: ConnectionProvider, matcher: Matcher, review: StandReview
) -> RecoveryQuality:
    """Reproduce the failure and verify the provisional replacement inside one savepoint."""
    if graph_id(matcher.airport_graph) != review.graph_id:
        raise ValueError("review and matcher require the same graph")
    key = review.flight_id
    with rehearse_stand(database, review) as tx:
        repo = FlightObservationRepository(tx)
        item = repo.match_tracks_batch("arrival", [key]).get(key)
        if not item or item.stand != review.stand or item.od_error:
            raise ValueError("provisional OD unavailable")
        timed = repo.chronological_flights_batch("arrival", [key]).get(key)
        before, after = match_batch(matcher, [(key, replace(item, stand=None)), (key, item)])
        if before.failure_type != "missing_od":
            raise ValueError("missing_od not reproduced")
        quality = assess_recovery(
            after,
            timed,
            movement="arrival",
            expected_stand=review.stand,
            expected_runway=(item.runway or "").strip() or None,
        )
        if review_tier(quality) not in ("constraint_only_warning", "no_flags"):
            return quality
        results = FlightMatchResultRepository(tx)
        writer = MatchResultWriter(
            matcher.airport_graph, review.graph_id, results, config=asdict(matcher.config)
        )
        write_item = writer.build_from_outcome("arrival", key, after)
        writer.write_batch([write_item])
        identity = database_flight_key("arrival", key)
        stored = results.get_by_keys(review.graph_id, [identity]).get(identity)
        if (
            not stored
            or stored.status != "success"
            or not stored.route_id
            or stored.route_id != write_item.record.route_id
        ):
            raise RuntimeError("provisional match verification failed")
        return quality
