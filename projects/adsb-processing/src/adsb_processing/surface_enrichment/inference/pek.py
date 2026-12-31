"""July within-library completion, using the active C2 snapshot."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sqlalchemy.orm import Session

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.flight.inference_store import Evidence, evidence, unprocessed
from adsb_processing.flight.observations import time_tracks
from adsb_processing.flight.reference_quality import timing_pool
from adsb_processing.route_library.inference import physical_routes
from adsb_processing.route_library.models import deserialize_edges
from adsb_processing.surface_enrichment.reference.adapter import prepare_windows
from adsb_processing.surface_enrichment.shared.aprons import ZBAA_MAPPING, load_aprons
from adsb_processing.surface_enrichment.shared.performance import StageTimer

from .adapter import FlightBank, route_spec

VERSION = "pek-july-c3"


def donor_order(rows: dict[int, Evidence]) -> dict[int, int]:
    def key(pk: int):
        m = rows[pk].match
        return m.event_time, m.number, pk

    return {pk: i for i, pk in enumerate(sorted(rows, key=key))}


def _complete_windows(
    session: Session,
    identity: str,
    airport: str,
    aprons: Mapping[str, str],
    rows: dict[int, Evidence],
) -> None:
    """Release the full match and window maps before collecting donor tracks."""
    if all("boundary_epoch" in r.review for r in rows.values()):
        return
    # Failed matches exit C2 before assessment. Reuse C2's in-memory completion for them.
    _, pool = timing_pool(session, identity, airport)
    matches = {
        pk: replace(
            r.match,
            matched_stand=r.candidate or r.match.matched_stand,
            matched_runway=r.match.time_axis or r.match.matched_runway or r.diagnostic_runway,
        )
        for pk, r in rows.items()
    }
    windows = prepare_windows(pool, aprons, matches)
    for pk, r in rows.items():
        if pk in windows and "boundary_epoch" not in r.review:
            w = windows[pk]
            r.review.update(boundary_epoch=w.ed, block_epoch=w.bl)


def prepare_bank(
    session: Session,
    graph: AirportGraph,
    identity: str,
    airport: str,
    mapping: Mapping[str, str] | None,
) -> tuple[FlightBank, dict[int, Evidence], dict[str, Any]]:
    aprons = (graph.stand_apron_map() or load_aprons(ZBAA_MAPPING)) if mapping is None else mapping
    routes = {
        r["route_id"]: route_spec(
            r["movement"],
            r["stand_ref"],
            r["runway_ref"],
            r["apron_group"],
            r["stem_id"],
            r["route_id"],
            r["link_id"],
            deserialize_edges(r["edges_json"]),
            len(deserialize_edges(r["stem_edges"])),
            r["shared"],
        )
        for r in physical_routes(session, identity, airport)
    }
    bank = FlightBank(stand_anchors(graph, geographic=True), aprons, routes)
    timer = StageTimer("donors")
    rows = evidence(session, identity, airport, for_prediction=True)
    _complete_windows(session, identity, airport, aprons, rows)
    timer.mark("evidence_and_windows")
    donors = {pk: r for pk, r in rows.items() if r.admitted}
    remaining = set(donors)
    for pk, fixes in time_tracks(session, airport, remaining, active_only=False):
        bank.collect(donors[pk], fixes)
        remaining.remove(pk)
    if remaining:
        raise ValueError(f"Missing C2 donor tracks: {sorted(remaining)[:10]}")
    timer.mark("tracks")
    bank.finish(donor_order(donors))
    timer.mark("indexes")
    return (
        bank,
        rows,
        dict(
            donors=len(donors),
            unmatched_jobs=unprocessed(session, identity, airport),
            missing_sources=["历史专项复核表", "跨月补录", "历史人工个案"],
            stand_aprons=len(aprons),
        ),
    )
