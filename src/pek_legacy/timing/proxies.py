"""PEK boundary, align and proxies rules using local projected observations."""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import dist
from statistics import median, quantiles

import numpy as np
from scipy.spatial import KDTree

from flight.timing.models import Bin, EventEstimate, GroundPoint, Proxy, missing
from flight.timing.resolution import Estimates
from flight.turnaround import XY, BlockEvidence, Event

_ANCHOR_CACHE: tuple[int, int, tuple[str, XY] | None, KDTree] | None = None


def _nearest_anchor_dist(center: XY, anchors: Mapping[str, XY]) -> float:
    global _ANCHOR_CACHE
    n = len(anchors)
    if n <= 8:
        return min(dist(center, x) for x in anchors.values())
    first = next(iter(anchors.items()), None)
    if (
        _ANCHOR_CACHE is not None
        and _ANCHOR_CACHE[0] == id(anchors)
        and _ANCHOR_CACHE[1] == n
        and _ANCHOR_CACHE[2] == first
    ):
        tree = _ANCHOR_CACHE[3]
    else:
        tree = KDTree(np.asarray(list(anchors.values()), dtype=float))
        _ANCHOR_CACHE = (id(anchors), n, first, tree)
    return float(tree.query(center)[0])


@dataclass(frozen=True, slots=True)
class Cut:
    pk: int
    day: int
    seconds: float


def bucket(op: str, d: float, v: float) -> Bin:
    return (
        op,
        bisect_right((12, 22, 35, 50, 75, 100, 130, 165, 201), d),
        bisect_right((1, 4, 8, 13, 21, 32, 46), v),
    )


class ShortTimes:
    def __init__(self) -> None:
        self.cuts: dict[Bin, list[Cut]] = defaultdict(list)
        self.enabled: dict[Bin, tuple[float, float, float]] = {}

    def learn(self, e: Event, stand: XY, points: Sequence[GroundPoint], block: datetime) -> None:
        assert e.time
        s = 1 if e.movement == "arrival" else -1
        day = int((e.time.timestamp() + 28800) // 86400)
        seen = set()
        for p in points:
            gap = (block - p.time).total_seconds() * s
            if not (0 < gap <= 360 and (p.time - e.time).total_seconds() * s > 75 and p.kmh < 45):
                continue
            d = dist(p.xy, stand)
            cell = (int(d // 10), int(p.kmh // 4))
            if d <= 200 and cell not in seen:
                seen.add(cell)
                self.cuts[bucket(e.movement, round(d, 1), p.kmh)].append(Cut(e.pk, day, gap))

    def fit(self) -> None:
        self.enabled.clear()
        for key, rows in self.cuts.items():
            if len(rows) < 70:
                continue
            train = [r.seconds for r in rows if r.day % 5]
            test = [r for r in rows if not r.day % 5]
            if not train or len({r.pk for r in test}) < 18:
                continue
            center = median(train)
            errors = [abs(r.seconds - center) for r in test]
            gaps = [r.seconds for r in rows]
            qs = quantiles(gaps, n=10, method="inclusive")
            if (
                median(errors) <= 28
                and quantiles(errors, n=10, method="inclusive")[-1] <= 80
                and qs[-1] <= 230
            ):
                self.enabled[key] = (qs[0], median(gaps), qs[-1])

    def predict(self, p: Proxy) -> EventEstimate | None:
        if p.key not in self.enabled:
            return None
        lo, mid, hi = self.enabled[p.key]
        arrival = p.key[0] == "arrival"
        if not 100 <= p.elapsed + mid <= (4000 if arrival else 6300):
            return None

        def at(delta: float) -> datetime:
            return p.time + timedelta(seconds=round(delta) * (1 if arrival else -1))

        a, b = at(lo), at(hi)
        return EventEstimate(
            at(mid),
            "short_extrapolation",
            "track_extrapolated",
            "low",
            min(a, b),
            max(a, b),
            ("empirical_p10_p90",),
        )


def terminal_center(g: Sequence[GroundPoint]) -> tuple[list[GroundPoint], XY]:
    """boundary.py:13-23, in runway-facing scan order."""
    a = g[0]
    cluster: list[GroundPoint] = []
    for p in g:
        if (
            p.kmh > 5.56
            or dist(p.xy, a.xy) > 24
            or (cluster and abs((p.time - cluster[-1].time).total_seconds()) > 90)
        ):
            break
        cluster.append(p)
    group = cluster or [a]
    center = (median(p.xy[0] for p in group), median(p.xy[1] for p in group))
    return cluster, center


def terminal(
    e: Event, points: Sequence[GroundPoint], anchors: Mapping[str, XY], model: ShortTimes
) -> tuple[EventEstimate, Proxy | None]:
    observed, proxy, _ = terminal_observation(e, points, anchors, model)
    return observed, proxy


def block_evidence(
    e: Event, points: Sequence[GroundPoint], anchors: Mapping[str, XY]
) -> BlockEvidence:
    """Pre-model evidence only. Never use a later inferred stand or paired estimate."""
    observed, _, endpoint = terminal_observation(e, points, anchors, None)
    if endpoint is None:
        return BlockEvidence(None, "missing", None, None)
    return BlockEvidence(observed.time, observed.method, endpoint.center, endpoint.speed)


@dataclass(frozen=True, slots=True)
class Endpoint:
    center: XY
    speed: float
    nearest: float
    assigned: float | None


def terminal_observation(
    e: Event,
    points: Sequence[GroundPoint],
    anchors: Mapping[str, XY],
    model: ShortTimes | None,
) -> tuple[EventEstimate, Proxy | None, Endpoint | None]:
    if not e.time or not anchors:
        return missing("no_hint_or_anchors"), None, None
    ar = e.movement == "arrival"
    s = 1 if ar else -1
    limit = 5400 if ar else 7200
    g = [
        p for p in points if 0 < (p.time - e.time).total_seconds() * s < limit and 0 <= p.kmh <= 120
    ]
    if ar:
        g.reverse()
    if not g:
        return missing("no_surface_track"), None, None
    a = g[0]
    cluster, center = terminal_center(g)
    stand = anchors.get(e.stand or "")
    assigned = dist(center, stand) if stand else None
    nearest = _nearest_anchor_dist(center, anchors)
    endpoint = Endpoint(center, a.kmh, nearest, assigned)
    group = cluster or [a]
    span = abs((a.time - group[-1].time).total_seconds())
    zero = next((p for p in reversed(cluster) if p.kmh <= 0.1), None)
    slow = next((p for p in reversed(cluster) if p.kmh <= 3.705), None)
    boundary = zero or slow or group[-1]

    def dt(p: GroundPoint) -> float:
        return (boundary.time - p.time).total_seconds() * s

    move = next((p for p in g if dt(p) > 0 and (p.kmh > 3.705 or dist(p.xy, center) > 20)), None)
    if move and dist(move.xy, boundary.xy) > max(60, dt(move) * 22):
        return missing("position_jump"), None, endpoint
    if not any(0 < dt(p) <= 480 and p.kmh >= 7.4 and dist(p.xy, center) >= 80 for p in g):
        return missing("short_or_disconnected"), None, endpoint
    near = nearest <= 38 or (assigned is not None and assigned <= 48)
    # align.py:54-77. The archive transition table is unavailable locally.
    bad_place = assigned is not None and assigned > 130 and nearest > 55
    within = near and a.kmh <= 5.56 and (assigned is None or assigned <= 70) and bool(cluster)
    result = None
    if zero and move and 1 <= dt(move) <= 90:
        full = len(cluster) >= 2 and span >= 5 and not bad_place and (near or span >= 10)
        if full or within:
            result = EventEstimate(
                zero.time if ar else move.time,
                "transition" if full else "stop_near_stand",
                "track_observed",
                "medium" if full else "low",
                min(zero.time, move.time),
                max(zero.time, move.time),
            )
    if not result and within and slow and nearest <= 32:
        result = EventEstimate(slow.time, "slow_near_stand", "track_observed", "low", None, None)
    issue = "location_inconsistent" if bad_place else "insufficient_stop_evidence"
    if result and result.time:
        if not 90 <= (result.time - e.time).total_seconds() * s <= limit:
            return missing("time_inconsistent"), None, endpoint
        # turn.py:5-7 only withdraws surviving blocks. Keep proxies.py:39 reachable.
        if (assigned is not None and assigned > 65) or nearest > 70:
            issue = "stop_far_from_assigned_stand"
        else:
            if model and stand and assigned is not None and assigned <= 22 and result.lower:
                model.learn(e, stand, g, result.time)
            return result, None, endpoint
    if stand and 1 <= a.kmh <= 32:
        d = dist(a.xy, stand)
        other = next((p for p in g if dist(p.xy, center) > 40), g[-1])
        if d <= (140 if ar else 150) and dist(other.xy, stand) > d + 8:
            return (
                missing("pending_proxy"),
                Proxy(bucket(e.movement, d, a.kmh), a.time, (a.time - e.time).total_seconds() * s),
                endpoint,
            )
    return missing(issue), None, endpoint


def preferred_evidence(e: Event, r: Estimates) -> bool:
    """resolve.py:134-143. The caller separately requires empty final time_checks."""
    runway_preferred = (
        r.wheel.source in ("track_fit", "track_observed")
        and r.wheel.confidence == "medium"
        and r.edge.method == "crossing"
        and r.edge.lower is not None
        and r.edge.upper is not None
        and (r.edge.upper - r.edge.lower).total_seconds() <= 20
        and "support_roll" in r.edge.reasons
    )
    # proxies.py:44-48 groups both bracketed methods as transitions.
    return (
        runway_preferred
        and r.block.method in ("transition", "stop_near_stand", "rechecked_transition")
        and bool(e.stand)
        and r.nearest_stand_m is not None
        and r.nearest_stand_m <= 50
        and (r.assigned_stand_m is None or r.assigned_stand_m <= 55)
    )


def overlapping_blocks(
    arrival: datetime | None,
    departure: datetime | None,
    arrival_event: datetime | None,
    departure_event: datetime | None,
) -> tuple[bool, bool]:
    """proxies.py:49-55. Evaluate both sides against the same original timestamps."""
    cross = arrival is not None and departure is not None and arrival >= departure
    return (
        cross
        or (arrival is not None and departure_event is not None and arrival >= departure_event),
        cross
        or (departure is not None and arrival_event is not None and departure <= arrival_event),
    )
