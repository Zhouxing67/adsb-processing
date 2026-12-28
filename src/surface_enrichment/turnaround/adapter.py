"""Adapt PEK pre-pairing observations and final stand-change evidence."""

from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime
from typing import Any

from airport_surface import AirportGraph
from flight.timing.models import RawFix, TimeFlight
from flight.turnaround import XY, BlockEvidence, Event, Turnaround
from pek_legacy.stand_change import End, StandIndex, decide, distance, dwell_minutes
from pek_legacy.timing.proxies import ProjectedAnchors as ProjectedAnchors
from pek_legacy.timing.proxies import block_evidence
from pek_legacy.turnaround import stand_rule as stand_rule
from surface_enrichment.shared.geometry import stand_anchors
from surface_enrichment.shared.ground import ground_points


def observed_block(
    event: Event, fixes: list[RawFix], graph: AirportGraph, anchors: Mapping[str, XY]
) -> BlockEvidence:
    return block_evidence(event, ground_points(fixes, graph), anchors)


def stand_origin(flight: TimeFlight) -> tuple[bool, str]:
    revision = flight.stand_revision
    if revision is None:
        return bool(flight.event.stand), "reported" if flight.event.stand else "unresolved"
    original = revision.get("original_value")
    if "original_value" not in revision and revision.get("written") is True:
        original = revision.get("previous_value")
    return bool(isinstance(original, str) and original.strip()), revision.get("source") or "revised"


class StandChanges:
    """O2 runs on already paired, non-shared flights. Only arrivals carry V4 labels."""

    def __init__(
        self,
        graph: AirportGraph,
        flights: Mapping[int, TimeFlight],
        pairs: list[Turnaround],
        shared: set[int],
    ):
        anchors = stand_anchors(graph, geographic=True)
        self.index = StandIndex(anchors) if len(anchors) >= 2 else None
        self.shared = shared
        self.paired = {p.arrival_pk: p.departure_pk for p in pairs}
        self.targets: set[int] = set()
        self.ends: dict[int, End] = {}
        for pair in pairs:
            a, d = pair.arrival_pk, pair.departure_pk
            left, right = flights[a].event.stand, flights[d].event.stand
            if left and right and left != right and left in anchors and right in anchors:
                self.targets.update((a, d))

    def observe(self, flight: TimeFlight, fixes: list[RawFix]) -> None:
        e = flight.event
        if e.pk not in self.targets or not self.index or not e.time or not e.stand:
            return
        # Original raw tracks precede project clipping. Database speed is in knots.
        pts = [
            (p.timestamp.timestamp(), p.longitude, p.latitude, p.altitude, p.speed * 1.852)
            for p in fixes
            if p.altitude is not None and p.speed is not None
        ]
        original, source = stand_origin(flight)
        end = self.index.observe(
            pts, int(e.time.timestamp()), e.movement == "arrival", e.stand, original, source
        )
        if end:
            self.ends[e.pk] = end

    def evaluate(
        self, arr: Event, dep: Event, aibt: datetime | None, aobt: datetime | None
    ) -> dict[str, Any] | None:
        if not arr.stand or not dep.stand or arr.stand == dep.stand:
            return None
        dwell = dwell_minutes(
            aibt.timestamp() if aibt else None, aobt.timestamp() if aobt else None
        )
        result: dict[str, Any] = dict(dwell_min=dwell, confidence=None, departure_stand=dep.stand)
        if not self.index or arr.pk not in self.targets:
            return dict(result, reason="missing_anchor")
        a, d = self.ends.get(arr.pk), self.ends.get(dep.pk)
        if a is None or d is None:
            return dict(result, reason="missing_endpoint")
        sep = distance(self.index.anchors[a.stand], self.index.anchors[d.stand])
        # screen_turnarounds excludes shared tracks and ambiguous same-time events.
        reason, grade = decide(
            a,
            d,
            sep,
            dwell,
            both_primary=self.paired.get(arr.pk) == dep.pk,
            shared_track=arr.pk in self.shared or dep.pk in self.shared,
        )
        result.update(arrival=asdict(a), departure=asdict(d), separation_m=sep, reason=reason)
        if a.near and d.near and a.epoch < d.epoch and (a.alternate or d.alternate):
            result["alternate_stop"] = True
        if grade:
            result["confidence"] = {"高": "high", "中": "medium", "低": "low"}[grade]
            result["stand_change"] = dep.stand
        return result
