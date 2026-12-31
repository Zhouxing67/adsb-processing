"""Batch-local indexes for missing OD pairs. No synthetic Exact enters the library."""

import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from hashlib import sha256
from math import dist
from typing import Any

from adsb_processing.path_map.inference.geometry import (
    Candidate,
    Fit,
    RouteInferenceResult,
    compare,
)
from adsb_processing.path_map.inference.splice import Splices
from adsb_processing.route_library.inference import OD, Library

from .adapter import Track, cost


def rank(
    track: Track, choices: Sequence[Candidate], metrics: dict[str, Any]
) -> tuple[Candidate, Fit, float | None]:
    scored = [(c, compare(track.points, c)) for c in choices]
    scored.sort(key=lambda p: (cost(p[1]), p[0].stem_id, p[0].route_id))
    best, f = scored[0]
    gap = next((cost(other) - cost(f) for c, other in scored if c.stem_id != best.stem_id), None)
    metrics.update(
        asdict(f),
        candidates=len(choices),
        source_route=best.route_id,
        best_stem=best.stem_id,
        gap=gap,
        cost=cost(f),
    )
    return best, f, gap


class Fallback:
    def __init__(self, library: Library, aprons: Mapping[str, str]):
        self.aprons = {s: g for s, g in aprons.items() if g.strip()}
        self.summary = dict(
            stands=len(self.aprons),
            groups=len(set(self.aprons.values())),
            digest=sha256(json.dumps(self.aprons, sort_keys=True).encode()).hexdigest()
            if self.aprons
            else None,
        )
        self.splices = Splices((key, c) for key, refs in library.items() for c in refs)
        self.cache: dict[OD, list[Candidate]] = {}
        self.near: dict[OD, list[tuple[str, Candidate]]] = defaultdict(list)
        for (movement, stand, runway), refs in library.items():
            group = self.aprons.get(stand)
            if group:
                self.near[movement, group, runway].extend(
                    (stand, c) for c in refs if c.shared_edges
                )

    def predict(
        self, key: OD, track: Track, risk: bool, metrics: dict[str, Any]
    ) -> RouteInferenceResult:
        movement, stand, runway = key
        n = len(track.points)
        if not n:
            return RouteInferenceResult("no_window_points")
        if n < 5 or track.radius < 350:
            return RouteInferenceResult("insufficient_movement")
        if key not in self.cache:
            self.cache[key] = self.splices.candidates(key)
        choices = self.cache[key]
        if choices:
            best, f, gap = rank(track, choices, metrics)
            metrics.update(turn_count=best.count)
            if gap is not None and gap < 4:
                return RouteInferenceResult("ambiguous_stem")
            if (
                f.hit < 0.76
                or f.md > 40
                or f.rev > 100
                or f.back > 0.18
                or f.rhit < 0.64
                or f.span < 0.35
            ):
                return RouteInferenceResult("splice_mismatch")
            unique = sum(c.stem_id == best.stem_id for c in choices) == 1
            link = best.link_id if unique else None
            return RouteInferenceResult(
                "splice_with_link" if link else "splice_stem_only",
                "junction_splice",
                "low",
                best.stem_id,
                link_id=link,
            )
        if risk:
            return RouteInferenceResult("adjacent_risk")
        group = self.aprons.get(stand)
        metrics.update(apron_group=group, apron_digest=self.summary["digest"])
        if not group:
            return RouteInferenceResult("unknown_apron")
        if n < 6 or track.radius < 500:
            return RouteInferenceResult("insufficient_movement")
        if metrics.get("stand_m", float("inf")) > 95 or metrics.get("runway_m", float("inf")) > 240:
            return RouteInferenceResult("adjacent_endpoints")
        si, ri = (-1, 0) if movement == "arrival" else (0, -1)
        donors: dict[str, set[str]] = defaultdict(set)
        nearby = []
        for ref, c in self.near.get((movement, group, runway), ()):
            if ref == stand:
                continue
            if (
                dist(track.points[si], c.line.coords[si]) <= 360
                and dist(track.points[ri], c.line.coords[ri]) <= 540
            ):
                donors[c.stem_id].add(ref)
                nearby.append(c)
        shared = [c for c in nearby if len(donors[c.stem_id]) >= 2]
        if not shared:
            return RouteInferenceResult("no_shared_neighbor")
        best, f, gap = rank(track, shared, metrics)
        metrics.update(donor_stands=sorted(donors[best.stem_id]))
        if gap is not None and gap < 5:
            return RouteInferenceResult("ambiguous_stem")
        if (
            f.hit < 0.8
            or f.md > 30
            or f.rev > 65
            or f.back > 0.15
            or f.rhit < 0.73
            or f.span < 0.35
        ):
            return RouteInferenceResult("adjacent_mismatch")
        return RouteInferenceResult(
            "shared_neighbor_stem", "adjacent_stand_track", "low", best.stem_id
        )
