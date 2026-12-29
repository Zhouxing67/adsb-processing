"""Read-only replay of stand proposals from turnaround screening."""

from collections import Counter
from dataclasses import replace

from airport_surface import graph_id
from flight.observations import FlightObservationRepository
from flight.turnaround.stops import StopConfig
from path_map import Matcher, match_batch
from path_map.quality.recovery import assess_recovery
from surface_enrichment.recovery.assessment import record_quality, review_tier
from surface_enrichment.shared.geometry import stand_anchors as stand_anchors

from .evidence import cluster_support, terminal_cluster
from .screening import Preview as Preview
from .screening import preview_turnarounds as preview_turnarounds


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
        flights = observations.match_tracks_batch("arrival", batch)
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
