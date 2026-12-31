"""Persist screening evidence separately from the operational OD fields."""

from collections.abc import Iterator
from dataclasses import asdict

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.db import ConnectionProvider
from adsb_processing.flight.turnaround.store import Enrichment, replace_screening
from adsb_processing.surface_enrichment.shared.performance import StageTimer

from .evidence import cluster_support
from .screening import Preview


def _records(preview: Preview, graph: AirportGraph) -> Iterator[Enrichment]:
    anchors = stand_anchors(graph)
    candidates = {
        p.candidate_for: p for p in preview.screening.pairs if p.candidate_for is not None
    }
    for pk, event in preview.events.items():
        track = preview.shared.get(pk)
        pair = candidates.get(pk)
        stand = pair.stand_candidate if pair else None
        cluster = event.stop.cluster if event.stop else None
        evidence = {}
        if pair:
            evidence["interval_rule"] = pair.interval_rule
            evidence["block_available"] = bool(event.block and event.block.time)
        if event.block is not None:
            block = event.block
            evidence["pre_pair_block"] = {
                "method": block.method,
                "time": block.time.isoformat() if block.time else None,
                "anchor": block.anchor,
                "end_kmh": block.end_kmh,
            }
        if track:
            evidence["overlap"] = asdict(track)
        if cluster:
            evidence["terminal_cluster"] = {
                "start": cluster.start.isoformat(),
                "end": cluster.end.isoformat(),
                "transition": cluster.transition.isoformat() if cluster.transition else None,
                "point_count": cluster.point_count,
                "zero_count": cluster.zero_count,
                "x_m": cluster.x_m,
                "y_m": cluster.y_m,
            }
        if stand:
            if track or event.protected or event.stand:
                raise ValueError("invalid candidate target")
            evidence["candidate_anchor_available"] = stand in anchors
            evidence["support"] = cluster_support(
                cluster,
                stand,
                anchors,
                near_m=preview.config.near_m,
                margin_m=preview.config.anchor_margin_m,
            )
        yield Enrichment(
            pk,
            track,
            preview.screening.unpaired.get(pk),
            stand,
            "paired_turnaround" if stand else None,
            evidence,
        )


def save_screening(database: ConnectionProvider, graph: AirportGraph, preview: Preview) -> None:
    """Explicit opt-in for derived records. The preview CLI never invokes this."""
    if graph_id(graph) != preview.graph_id or preview.stop_config is None:
        raise ValueError("a cluster-enabled preview of the same graph is required")
    timer = StageTimer("screening")
    replace_screening(
        database,
        airport=preview.airport,
        graph_id=preview.graph_id,
        source_times=preview.source_times,
        records=_records(preview, graph),
        pairs=preview.screening.pairs,
    )
    timer.mark("persistence")
