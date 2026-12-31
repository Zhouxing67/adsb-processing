"""Read-only turnaround screening. Event gaps are not block-to-block dwell times."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from math import dist, isfinite
from typing import Literal

from .stops import StopCluster

type XY = tuple[float, float]
type TowStatus = Literal["same_stand", "suspected_tow", "mismatch_unconfirmed", "insufficient"]


@dataclass(frozen=True, slots=True)
class TurnaroundConfig:
    short_min: float = 180
    risk_min: float = 12
    slow_kt: float = 2
    near_m: float = 20
    separation_m: float = 100
    min_shared: int = 5
    overlap: float = 0.6
    anchor_margin_m: float = 10
    alignment_min: float = 10
    separation_min: float = 30

    def __post_init__(self) -> None:
        for value in (
            self.short_min,
            self.risk_min,
            self.slow_kt,
            self.near_m,
            self.separation_m,
            self.min_shared,
            self.overlap,
            self.anchor_margin_m,
            self.alignment_min,
            self.separation_min,
        ):
            if not isfinite(value) or value <= 0:
                raise ValueError("screening thresholds must be positive and finite")
        if (
            self.risk_min > self.short_min
            or self.overlap > 1
            or self.alignment_min >= self.separation_min
        ):
            raise ValueError("invalid turnaround interval or overlap ratio")


@dataclass(frozen=True, slots=True)
class Stop:
    time: datetime
    xy: XY
    speed_kt: float
    cluster: StopCluster | None = None


@dataclass(frozen=True, slots=True)
class BlockEvidence:
    time: datetime | None
    method: str
    anchor: XY | None
    end_kmh: float | None


@dataclass(frozen=True, slots=True)
class Event:
    pk: int
    registration: str
    movement: Literal["arrival", "departure"]
    time: datetime | None
    stand: str | None
    stop: Stop | None = None
    protected: bool = False
    missing_od: bool = False
    runway_end_time: datetime | None = None
    block: BlockEvidence | None = None


@dataclass(frozen=True, slots=True)
class Turnaround:
    arrival_pk: int
    departure_pk: int
    event_gap_min: float
    tow_status: TowStatus
    confidence: Literal["high", "medium", "low"] | None
    candidate_for: int | None
    stand_candidate: str | None
    reason: str
    interval_rule: str | None = None


@dataclass(slots=True)
class Screening:
    pairs: list[Turnaround]
    unpaired: dict[int, str]


type StandRule = Callable[[Event, Event, float, XY | None], str]


def _evaluate(
    arr: Event,
    dep: Event,
    gap: float,
    anchors: Mapping[str, XY],
    config: TurnaroundConfig,
    stand_rule: StandRule | None,
) -> Turnaround:
    def result(
        status: TowStatus,
        reason: str,
        confidence: Literal["high", "medium", "low"] | None = None,
        target: int | None = None,
        candidate: str | None = None,
    ) -> Turnaround:
        return Turnaround(arr.pk, dep.pk, gap, status, confidence, target, candidate, reason)

    if arr.protected or dep.protected:
        return result("insufficient", "review_or_conflict")
    if gap < config.risk_min:
        return result("insufficient", "short_interval_risk")
    if arr.stand and dep.stand and arr.stand == dep.stand:
        return result("same_stand", "labels_agree")
    if not arr.stand or not dep.stand:
        target, donor = (arr, dep) if not arr.stand else (dep, arr)
        if not donor.stand:
            return result("insufficient", "both_missing")
        decision = None
        if stand_rule:
            decision = stand_rule(arr, dep, gap, anchors.get(donor.stand))
            if decision not in ("block_3h", "event_3h"):
                return result("insufficient", decision)
        elif gap > config.short_min:
            return result("insufficient", "long_interval")
        reason = "target_supported" if target.stop else "opposite_only"
        return replace(
            result("insufficient", reason, target=target.pk, candidate=donor.stand),
            interval_rule=decision,
        )

    a, b = anchors.get(arr.stand), anchors.get(dep.stand)
    if a is None or b is None or not arr.stop or not dep.stop:
        return result("mismatch_unconfirmed", "missing_evidence")
    if arr.stop.time >= dep.stop.time:
        return result("mismatch_unconfirmed", "endpoint_time_conflict")
    radius = max(dist(a, arr.stop.xy), dist(b, dep.stop.xy))
    if radius > config.near_m or dist(a, b) < config.separation_m:
        return result("mismatch_unconfirmed", "weak_geometry")
    zeros = int(arr.stop.speed_kt == 0) + int(dep.stop.speed_kt == 0)
    return result("suspected_tow", "two_endpoints", "medium" if zeros == 2 else "low")


def screen_turnarounds(
    events: Iterable[Event],
    anchors: Mapping[str, XY],
    *,
    shared: Mapping[int, object],
    config: TurnaroundConfig = TurnaroundConfig(),
    stand_rule: StandRule | None = None,
) -> Screening:
    """Screen one airport across all months. Ambiguous events remain barriers."""
    timelines: dict[str, list[Event]] = defaultdict(list)
    unpaired: dict[int, str] = {}
    pairs: list[Turnaround] = []
    seen: set[int] = set()
    for event in events:
        if event.pk in seen:
            raise ValueError("duplicate flight_pk")
        seen.add(event.pk)
        registration = event.registration.strip().upper()
        if not registration:
            unpaired[event.pk] = "missing_registration"
        elif event.time is None:
            unpaired[event.pk] = "missing_event_time"
        else:
            if event.time.utcoffset() is None:
                raise ValueError("event time must be timezone-aware")
            timelines[registration].append(event)

    for timeline in timelines.values():
        counts = Counter(_instant(e) for e in timeline)
        pending: Event | None = None
        for event in sorted(timeline, key=_instant):
            unpaired[event.pk] = "no_adjacent_partner"
            if event.pk in shared or counts[_instant(event)] > 1:
                unpaired[event.pk] = "shared_track" if event.pk in shared else "ambiguous_time"
                pending = None
            elif event.movement == "arrival":
                pending = event
            elif pending is not None:
                gap = (_instant(event) - _instant(pending)).total_seconds() / 60
                pairs.append(_evaluate(pending, event, gap, anchors, config, stand_rule))
                del unpaired[pending.pk], unpaired[event.pk]
                pending = None
    pairs.sort(key=lambda p: p.arrival_pk)
    return Screening(pairs, unpaired)


def _instant(event: Event) -> datetime:
    assert event.time is not None
    return event.time.astimezone(UTC)


def mask_arrival_stand(
    arr: Event,
    dep: Event,
    anchors: Mapping[str, XY],
    config: TurnaroundConfig,
    *,
    stand_rule: StandRule | None = None,
    masked_block: BlockEvidence | None = None,
) -> Turnaround:
    """Replay one already paired case without the arrival's stand label."""
    if not arr.stand or not dep.stand:
        raise ValueError("masking requires two known stands")
    gap = (_instant(dep) - _instant(arr)).total_seconds() / 60
    return _evaluate(
        replace(arr, stand=None, block=masked_block), dep, gap, anchors, config, stand_rule
    )
