"""Print aggregate turnaround diagnostics without updating any flight or match."""

import argparse
import json
from collections import Counter

from airport_surface import load_graph
from cli.settings import load_settings
from db import PostgresConnection
from db.connection import TransactionConnection
from flight.observations import FlightObservationRepository
from flight.turnaround import TurnaroundConfig, mask_arrival_stand
from flight.turnaround.stops import StopConfig
from path_map import Matcher
from surface_enrichment.shared.geometry import stand_anchors
from surface_enrichment.turnaround.adapter import stand_rule
from surface_enrichment.turnaround.evidence import cluster_support
from surface_enrichment.turnaround.preview import (
    preview_turnarounds,
    replay_supported_arrivals,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airport", required=True, help="Exact local airport name in flights")
    parser.add_argument("--clusters", action="store_true", help="Audit terminal stop clusters")
    parser.add_argument(
        "--replay", action="store_true", help="Re-match supported arrivals in memory"
    )
    parser.add_argument(
        "--review-list",
        action="store_true",
        help="Include priority arrival IDs and proposed stands in replay output",
    )
    args = parser.parse_args()
    if args.review_list and not args.replay:
        parser.error("--review-list requires --replay")
    settings = load_settings()
    graph = load_graph(settings.graph_path)
    anchors = stand_anchors(graph)
    config = TurnaroundConfig()
    db = PostgresConnection(settings.database.dsn)
    try:
        quality: Counter[str] = Counter()
        near_quality: Counter[str] = Counter()
        candidates: dict[str, str] = {}
        with db.session() as session:
            tx = TransactionConnection(session)
            preview = preview_turnarounds(
                tx,
                graph,
                args.airport,
                config,
                mask_arrivals=True,
                stop_config=StopConfig(max_speed_kt=config.slow_kt) if args.clusters else None,
            )
            replay = (
                replay_supported_arrivals(
                    FlightObservationRepository(tx),
                    Matcher(graph, settings.matching),
                    preview,
                    diagnostics=quality,
                    near_transition=near_quality,
                    review_candidates=candidates if args.review_list else None,
                )
                if args.replay
                else None
            )
    finally:
        db.close()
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
            if args.clusters and pair.reason == "target_supported" and pair.stand_candidate:
                audit["missing_" + support(arr.pk, pair.stand_candidate)] += 1
        if args.clusters and pair.tow_status == "suspected_tow" and arr.stand and dep.stand:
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
            if args.clusters and result.reason == "target_supported" and result.stand_candidate:
                level = support(arr.pk, result.stand_candidate)
                audit["masked_" + level] += 1
                if result.stand_candidate != arr.stand:
                    audit["disagree_" + level] += 1
            if result.stand_candidate and result.stand_candidate != arr.stand:
                disagreements[result.reason] += 1
    print(
        json.dumps(
            {
                "graph_id": preview.graph_id,
                "supported_replay": replay,
                "arrival_review_candidates": candidates if args.review_list else None,
                "recovered_arrival": quality if args.replay else None,
                "recovered_near_transition": near_quality if args.replay else None,
                "cluster_audit": audit if args.clusters else None,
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
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
