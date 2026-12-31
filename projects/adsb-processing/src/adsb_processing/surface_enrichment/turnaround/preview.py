"""Read-only replay and aggregate diagnostics for turnaround screening."""

from collections import Counter
from dataclasses import replace
from typing import Any

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.db import ConnectionProvider
from adsb_processing.db.connection import TransactionConnection
from adsb_processing.flight.observations import FlightObservationRepository
from adsb_processing.flight.turnaround import TurnaroundConfig, mask_arrival_stand
from adsb_processing.flight.turnaround.stops import StopConfig
from adsb_processing.path_map import MatchConfig, Matcher, match_batch
from adsb_processing.path_map.quality.recovery import assess_recovery
from adsb_processing.surface_enrichment.recovery.assessment import record_quality, review_tier

from .adapter import stand_rule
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
                    cluster = terminal_cluster(timed[key], matcher.airport_graph.metric, config)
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


def audit_turnarounds(
    db: ConnectionProvider,
    graph: AirportGraph,
    airport: str,
    match_config: MatchConfig,
    *,
    clusters: bool = False,
    replay: bool = False,
    review_list: bool = False,
) -> dict[str, Any]:
    """Run read-only turnaround diagnostics, with optional in-transaction arrival replay."""
    if review_list and not replay:
        raise ValueError("--review-list requires --replay")
    anchors = stand_anchors(graph)
    config = TurnaroundConfig()
    quality: Counter[str] = Counter()
    near_quality: Counter[str] = Counter()
    candidates: dict[str, str] = {}
    with db.session() as session:
        tx = TransactionConnection(session)
        preview = preview_turnarounds(
            tx,
            graph,
            airport,
            config,
            mask_arrivals=True,
            stop_config=StopConfig(max_speed_kt=config.slow_kt) if clusters else None,
        )
        replay_counts = (
            replay_supported_arrivals(
                FlightObservationRepository(tx),
                Matcher(graph, match_config),
                preview,
                diagnostics=quality,
                near_transition=near_quality,
                review_candidates=candidates if review_list else None,
            )
            if replay
            else None
        )
    pairs = preview.screening.pairs
    unpaired = preview.screening.unpaired
    events = preview.events
    paired = [pk for pair in pairs for pk in (pair.arrival_pk, pair.departure_pk)]
    if len(set(paired)) != len(paired) or set(paired) != events.keys() - unpaired.keys():
        raise RuntimeError("Turnaround membership is not a partition")
    missing: Counter[str] = Counter()
    masked: Counter[str] = Counter()
    disagreements: Counter[str] = Counter()
    audit: Counter[str] = Counter()

    def support(pk: int, stand: str) -> str:
        stop = events[pk].stop
        return cluster_support(
            stop.cluster if stop else None,
            stand,
            anchors,
            near_m=config.near_m,
            margin_m=config.anchor_margin_m,
        )

    for pair in pairs:
        arr, dep = events[pair.arrival_pk], events[pair.departure_pk]
        if arr.missing_od and not arr.stand:
            missing[pair.reason] += 1
            if clusters and pair.reason == "target_supported" and pair.stand_candidate:
                audit["missing_" + support(arr.pk, pair.stand_candidate)] += 1
        if clusters and pair.tow_status == "suspected_tow" and arr.stand and dep.stand:
            levels = [support(arr.pk, arr.stand), support(dep.pk, dep.stand)]
            audit["tow_near_ends_" + str(sum(x.startswith("near_") for x in levels))] += 1
            if levels == ["near_transition", "near_transition"]:
                audit["tow_both_transitions"] += 1
        if arr.stand and dep.stand:
            result = mask_arrival_stand(
                arr,
                dep,
                anchors,
                config,
                stand_rule=stand_rule,
                masked_block=preview.masked_blocks.get(arr.pk),
            )
            masked[result.reason] += 1
            if clusters and result.reason == "target_supported" and result.stand_candidate:
                level = support(arr.pk, result.stand_candidate)
                audit["masked_" + level] += 1
                if result.stand_candidate != arr.stand:
                    audit["disagree_" + level] += 1
            if result.stand_candidate and result.stand_candidate != arr.stand:
                disagreements[result.reason] += 1
    return {
        "graph_id": preview.graph_id,
        "supported_replay": replay_counts,
        "arrival_review_candidates": candidates if review_list else None,
        "recovered_arrival": quality if replay else None,
        "recovered_near_transition": near_quality if replay else None,
        "cluster_audit": audit if clusters else None,
        "anchors": len(anchors),
        "events": len(events),
        "shared": len(preview.shared),
        "track_roles": Counter(item.role for item in preview.shared.values()),
        "unpaired": Counter(unpaired.values()),
        "pairs": len(pairs),
        "status": Counter(p.tow_status for p in pairs),
        "reasons": Counter(p.reason for p in pairs),
        "paired_missing_od_arrivals_without_stand": missing,
        "masked_short_pairs": masked,
        "masked_disagreements": disagreements,
    }
