"""Bridge between current matched routes and the July reference catalog."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from airport_surface import AirportGraph
from flight.reference_quality import MatchInput, TimingEvidence
from flight.timing.models import RawFix
from path_map.decomposition import DecompositionConfig, DecompositionInput
from route_library.models import RouteEntry, deserialize_edges, make_route_id, serialize_edges
from route_library.reference import Parts, split_references
from surface_enrichment.shared.geometry import stand_anchors

from . import adapter


def unbound_route_ids(identity: str, matches: Iterable[MatchInput]) -> set[str]:
    """Project bridge for flight15.py:86-102. Never create a route or rewrite a match."""
    ids = set()
    for m in matches:
        if not (
            m.status == "success"
            and not m.route_id
            and m.unbound_edges
            and m.matched_stand
            and m.matched_runway
        ):
            continue
        edges = serialize_edges(deserialize_edges(m.unbound_edges))
        expected = make_route_id(identity, m.movement, m.matched_stand, m.matched_runway, edges)
        # Older imports can carry a noncanonical ID. flight15.py requires unique binding.
        if m.exact_route_ids and len(m.exact_route_ids) > 1:
            raise ValueError(
                f"Conflicting exact route IDs for flight_pk={m.flight_pk}: {m.exact_route_ids}"
            )
        ids.add(m.exact_route_ids[0] if m.exact_route_ids else expected)
    return ids


class Catalog:
    def __init__(
        self,
        graph: AirportGraph,
        identity: str,
        matches: dict[int, MatchInput],
        entries: list[RouteEntry],
        aprons: Mapping[str, str],
        pool: Iterable[TimingEvidence],
    ):
        self.windows = adapter.prepare_windows(pool, aprons, matches)
        self.locations = adapter.locations(stand_anchors(graph, geographic=True))
        self.routes: dict[str, DecompositionInput] = {}
        self.entries = {entry.route_id: entry for entry in entries}
        bound = {}
        for entry in entries:
            key = entry.route_id
            path = entry.resolve(graph, actual_graph_id=identity)
            move = "arrival" if entry.movement == "arrival" else "departure"
            self.routes[key] = DecompositionInput(
                key,
                move,
                entry.runway_ref,
                entry.stand_ref,
                path,
                adapter.apron(entry.stand_ref, aprons),
            )
            bound[move, entry.stand_ref, entry.runway_ref, entry.edges] = key
        self.reused: set[int] = set()
        self.order: dict[str, int] = {}
        for m in sorted(
            (r for r in matches.values() if r.status == "success"),
            key=lambda r: (r.event_time is None, r.event_time, r.number, r.flight_pk),
        ):
            if not m.route_id and m.unbound_edges:
                k = bound.get(
                    (
                        m.movement,
                        m.matched_stand,
                        m.matched_runway,
                        deserialize_edges(m.unbound_edges),
                    )
                )
                if k:
                    entry = self.entries[k]
                    self.reused.add(m.flight_pk)
                    m = replace(
                        m,
                        route_id=k,
                        route_status=entry.status,
                        anomaly_status=entry.anomaly_status,
                        same_path=True,
                    )
                    matches[m.flight_pk] = m
            if m.route_id and m.same_path:
                self.order.setdefault(m.route_id, len(self.order))

    def evaluate(self, m: MatchInput, fixes: list[RawFix], metrics: dict[str, Any]) -> list[str]:
        if m.status != "success":
            return ["match_failed"]
        if not m.fresh:
            return ["stale_evidence"]
        if m.track_role != "single":
            return ["shared_or_unchecked"]
        if not m.stand_ref or not m.runway_ref:
            metrics["matched_endpoint_fallback"] = True
            m = replace(
                m,
                stand_ref=m.stand_ref or m.matched_stand,
                runway_ref=m.runway_ref or m.matched_runway,
            )
        if not m.stand_ref or not m.runway_ref:
            return ["od_unresolved"]
        if m.stand_ref != m.matched_stand or m.runway_ref != m.matched_runway:
            return ["label_mismatch"]
        entry = self.entries.get(m.route_id or "")
        if m.flight_pk in self.reused:
            metrics["reused_binding"] = True
        if entry:
            metrics["apron_group"] = self.routes[entry.route_id].apron_group
        flags = adapter.flags_for(m)
        metrics.update(
            timing_tier=m.sample_tier,
            tow_status=m.tow_status,
            source_flags=flags,
            missing_coverage=m.coverage_ratio is None,
            missing_gap=m.max_gap_m is None,
        )
        length = m.matched_length
        if length is None and entry:
            length = entry.total_length_m
        w = self.windows.get(m.flight_pk)
        if w:
            metrics.update(
                edge_fill=w.edge_fill,
                block_fill=w.block_fill,
                boundary_epoch=w.ed,
                block_epoch=w.bl,
            )
        reasons, measure = adapter.assess_match(m, fixes, self.locations, length, flags, w)
        metrics.update(measure)
        metrics["pek_admitted"] = not reasons
        publication = []
        if m.stage not in ("trajectory", "od_bounded"):
            publication.append("unknown_stage")
        if not entry or not m.same_path:
            publication.append("route_unbound")
        elif entry.status not in ("candidate", "verified") or entry.anomaly_status != "passed":
            publication.append("route_not_passed")
        metrics["publication_reasons"] = publication
        return reasons + publication

    def parts(self, identity: str, counts: Counter[str], config: DecompositionConfig) -> Parts:
        ordered = [self.routes[k] for k in sorted(counts, key=self.order.__getitem__)]
        return split_references(
            identity,
            self.routes,
            counts,
            config,
            parts=adapter.decompose(ordered, config),
            share_links=True,
        )
