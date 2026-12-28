"""Retrospective PEK timing resolution and operational checks."""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from statistics import median

from .assembly import assemble_times
from .models import (
    EventEstimate,
    OccupancyQuantiles,
    Proxy,
    RunwayTimePoint,
    TimeFlight,
    TimingRow,
    missing,
)


@dataclass(frozen=True, slots=True)
class Limits:
    inside: datetime | None = None
    outside: datetime | None = None

    def estimate(
        self, wheel: datetime, ar: bool, seconds: float, prior: EventEstimate
    ) -> EventEstimate:
        s = 1 if ar else -1
        lo = (self.inside - wheel).total_seconds() * s if self.inside else None
        hi = (self.outside - wheel).total_seconds() * s if self.outside else None
        if lo is not None and not (4 <= lo <= 120 if ar else 10 <= lo <= 220):
            lo = None
        if hi is not None and not (20 <= hi <= 280 if ar else 37 <= hi <= 360):
            hi = None
        if lo is not None and hi is not None and lo >= hi:
            prior = replace(prior, reasons=(*prior.reasons, "disagreeing_bounds"))
            lo = hi = None
        run = round(seconds)
        if lo is not None:
            run = max(run, lo + 1)
        if hi is not None:
            run = min(run, hi - 1)
        if lo is not None and hi is not None and hi - lo < 2:
            run = hi
        method = "bounded_duration" if run != round(seconds) else "runway_median"
        return model_time(wheel + timedelta(seconds=s * run), method, prior)


def edge_limits(
    points: list[RunwayTimePoint], hint: datetime | None, ar: bool, length: float, width: float
) -> Limits:
    """Last inside and first outside in runway-to-apron order (PEK edge_review)."""
    if not hint:
        return Limits()
    inside = outside = None
    for p in points if ar else reversed(points):
        if p.speed_kt is None or p.altitude_m is None:
            continue
        u = p.along_m if ar else length - p.along_m
        dt = (p.timestamp - hint).total_seconds() * (1 if ar else -1)
        if not (
            length * (0.22 if ar else 0.30) <= u <= length + 220
            and -90 <= dt <= 420
            and -250 <= p.altitude_m <= 350
        ):
            continue
        v = p.speed_kt * 1.852
        q = abs(p.lateral_m)
        ground = abs(p.altitude_m) <= 60
        if u <= length and q <= width:
            if (ground or v >= 120) and v <= 310:
                inside = p
        elif outside is None and q <= 360 and ground and v <= 98:
            outside = p
    low = high = None
    if inside and inside.speed_kt is not None and inside.speed_kt * 1.852 <= (215 if ar else 200):
        low = inside.timestamp
    if (
        outside
        and outside.speed_kt is not None
        and outside.speed_kt * 1.852 <= (80 if ar else 60)
        and (ar or outside.along_m <= 1100)
    ):
        high = outside.timestamp
    return Limits(low, high)


@dataclass(slots=True)
class Estimates:
    wheel: EventEstimate
    edge: EventEstimate
    block: EventEstimate
    proxy: Proxy | None = None
    fast_deleted: bool = False
    shared: bool = False
    limits: Limits = Limits()
    geo_method: str = "no_evidence"
    runway_offset_s: int | None = None


def backcast_wheel(r: Estimates, occupancy_s: float, *, arrival: bool) -> EventEstimate:
    assert r.edge.time is not None
    duration = timedelta(seconds=round(occupancy_s))
    time = r.edge.time - duration if arrival else r.edge.time + duration
    return model_time(time, "edge_backcast", r.wheel)


def model_time(t: datetime, method: str, prior: EventEstimate) -> EventEstimate:
    return EventEstimate(t, method, "model_estimated", "low", None, None, prior.reasons)


def calibrate_edge(edge: EventEstimate, offset_s: float, *, arrival: bool) -> EventEstimate:
    """Apply an offset from the runway side, retaining the observed bracket."""
    if edge.time is None or edge.lower is None or edge.upper is None:
        return edge
    delta = timedelta(seconds=offset_s)
    time = edge.lower + delta if arrival else edge.upper - delta
    if not edge.lower <= time <= edge.upper:
        return edge
    return replace(
        edge,
        time=time,
        reasons=(*edge.reasons, "edge_calibrated"),
        source="model_estimated",
        confidence="low",
    )


def quantile_edge(r: Estimates, q: OccupancyQuantiles, *, arrival: bool) -> EventEstimate:
    wheel = r.wheel.time
    assert wheel is not None
    edge = r.limits.estimate(wheel, arrival, q.p50, r.edge)
    if not edge.time:
        return edge
    sign = 1 if arrival else -1
    delta = timedelta(seconds=sign * q.p10), timedelta(seconds=sign * q.p90)
    return replace(
        edge,
        method="runway_quantile" if edge.method == "runway_median" else "bounded_quantile",
        lower=min(edge.time, wheel + min(delta)),
        upper=max(edge.time, wheel + max(delta)),
        reasons=(*edge.reasons, "model_p10_p90"),
    )


type Group = tuple[str, str, str]


class Priors:
    """Local direct samples only. Never feed predictions back into the reference pool."""

    def __init__(self) -> None:
        self.occupancy: dict[Group, list[float]] = defaultdict(list)
        self.taxi: dict[Group, list[float]] = defaultdict(list)
        self.clock: dict[Group, list[float]] = defaultdict(list)
        self.cache: dict[tuple[str, Group], float | None] = {}

    def learn(self, f: TimeFlight, r: Estimates) -> None:
        e = f.event
        if (
            r.shared
            or not f.runway
            or f.runway_conflict
            or not r.wheel.time
            or r.wheel.confidence != "medium"
        ):
            return
        ar = e.movement == "arrival"
        s = 1 if ar else -1
        key = (e.movement, f.runway, "")
        if e.time:
            shift = (r.wheel.time - e.time).total_seconds()
            if abs(shift) <= 130:
                self.clock[(e.movement, f.runway, f.month)].append(shift)
        if not r.edge.time or r.edge.method != "crossing":
            return
        elapsed = (r.edge.time - r.wheel.time).total_seconds() * s
        if not (20 <= elapsed <= 110 if ar else 34 <= elapsed <= 200):
            return
        self.occupancy[key].append(elapsed)
        if e.stand and r.block.time and r.block.method == "transition":
            total = (r.block.time - r.wheel.time).total_seconds() * s
            if elapsed + 70 <= total <= (5400 if ar else 7200):
                self.taxi[(e.movement, f.runway, e.stand)].append(total)

    def lookup(self, name: str, key: Group) -> float | None:
        k = (name, key)
        if k not in self.cache:
            data = {"clock": self.clock, "occupancy": self.occupancy, "taxi": self.taxi}[name].get(
                key, []
            )
            self.cache[k] = median(data) if len(data) >= 15 else None
        return self.cache[k]


def reconcile_turnaround(
    arrival: Estimates, departure: Estimates, event_gap_min: float
) -> str | None:
    """Withdraw model blocks even on equality, then flag only strict inversions."""
    left, right = arrival.block.time, departure.block.time
    if left and right and left >= right:
        for result in (arrival, departure):
            if result.block.source == "model_estimated":
                result.block = missing("turnaround_model_conflict")
        left, right = arrival.block.time, departure.block.time
        if left and right and left > right:
            return "turnaround_inversion"
    return "short_pair" if event_gap_min < 25 else None


def classify(
    f: TimeFlight, r: Estimates, peer: int | None = None, pair_issue: str | None = None
) -> TimingRow:
    e = f.event
    t = assemble_times(movement=e.movement, wheel=r.wheel, edge=r.edge, block=r.block)
    flags = list(t.reasons)
    for reason in ("multiple_crossings", "disagreeing_bounds"):
        if reason in r.edge.reasons:
            flags.append(reason)
    ar = e.movement == "arrival"
    if r.shared:
        flags.append("shared_track")
    if f.runway_conflict or not f.runway:
        flags.append("runway_conflict" if f.runway_conflict else "no_runway")
    if r.wheel.time and e.time and abs((r.wheel.time - e.time).total_seconds()) > 130:
        flags.append("large_shift")
    occ = t.runway_occupancy_s
    if occ is not None and not (20 <= occ <= 110 if ar else 34 <= occ <= 200):
        flags.append("unusual_elapsed")
    if t.surface_taxi_s is not None and t.surface_taxi_s < 70:
        flags.append("short_taxi")
    if pair_issue:
        flags.append(pair_issue)
    if pair_issue == "turnaround_inversion":
        t = replace(t, taxi_in_s=None, taxi_out_s=None, surface_taxi_s=None)
    if r.shared:
        tier = "shared_track"
    elif pair_issue:
        tier = "turnaround_check"
    elif "time_inversion" in flags or "equal_event_times" in flags:
        tier = "block_check"
    elif t.surface_taxi_s is None or occ is None:
        tier = "missing_duration"
    elif flags:
        tier = "block_check"
    elif (
        r.wheel.confidence == "medium"
        and r.edge.source == "track_observed"
        and r.edge.method == "crossing"
        and r.edge.lower
        and r.edge.upper
        and (r.edge.upper - r.edge.lower).total_seconds() <= 20
        and "support_roll" in r.edge.reasons
        and r.block.method == "transition"
        and e.stand
        and not r.fast_deleted
    ):
        tier = "priority"
    else:
        tier = "estimated"
    return TimingRow(f, t, tier, tuple(flags), peer, r.fast_deleted)
