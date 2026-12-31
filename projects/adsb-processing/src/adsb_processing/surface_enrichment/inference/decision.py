"""Stage 3A-1. Rank Exact paths, compare distinct Stems, then consider a weak prior."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from adsb_processing.path_map.inference.geometry import Candidate, RouteInferenceResult, compare

from .adapter import Track, cost, grade


def decide(
    track: Track,
    candidates: Sequence[Candidate],
    *,
    same_stand: bool,
    risk: bool,
    seconds: float,
    metrics: dict[str, Any],
) -> RouteInferenceResult:
    if not candidates:
        return RouteInferenceResult("no_same_od")
    freq: Counter[str] = Counter()
    for c in candidates:
        freq[c.stem_id] += c.count
    mode = min(freq, key=lambda key: (-freq[key], key))
    total = freq.total()
    share = freq[mode] / total
    n = len(track.points)
    metrics.update(candidates=len(candidates), references=total, mode=mode, share=share)
    prior = (
        same_stand
        and not risk
        and total >= 5
        and share >= 0.8
        and 60 <= seconds <= 3600
        and not (n >= 4 and track.radius >= 300)
    )
    reason = "no_window_points"
    if n:
        scored = [(c, compare(track.points, c)) for c in candidates]
        scored.sort(key=lambda item: (cost(item[1]), item[0].route_id))
        best, fit = scored[0]
        first = cost(fit)
        second = next((cost(f) for c, f in scored if c.stem_id != best.stem_id), None)
        gap = None if second is None else second - first
        exact_gap = cost(scored[1][1]) - first if len(scored) > 1 else None
        metrics.update(
            asdict(fit),
            best_route=best.route_id,
            best_stem=best.stem_id,
            cost=first,
            gap=gap,
            exact_gap=exact_gap,
            ratio=(first + 1) / (second + 1) if second is not None else None,
        )
        level = grade(track, fit, freq[best.stem_id], gap)
        if level:
            if risk:
                level = "medium" if level == "high" else "low"
            full = (
                fit.rhit >= 0.8
                and fit.span >= 0.75
                and fit.md <= 25
                and (exact_gap is None or exact_gap >= 12)
                and metrics["stand_m"] <= 110
                and metrics["runway_m"] <= 210
            )
            return RouteInferenceResult(
                "exact_supported" if full else "stem_only",
                "same_od_track",
                level,
                best.stem_id,
                best.route_id if full else None,
                best.link_id if full else None,
            )
        prior = (
            prior and best.stem_id == mode and fit.hit >= 0.8 and fit.md <= 35 and fit.back <= 0.28
        )
        if fit.md > 36 or fit.hit < 0.74 or fit.back > 0.28:
            reason = "track_mismatch"
        elif n < 3 or track.radius < 240:
            reason = "insufficient_movement"
        elif gap is not None and gap < 4:
            reason = "ambiguous_stem"
        else:
            reason = "weak_support"
    if prior:
        return RouteInferenceResult("dominant_stem", "frequency_prior", "low", mode)
    return RouteInferenceResult(reason)
