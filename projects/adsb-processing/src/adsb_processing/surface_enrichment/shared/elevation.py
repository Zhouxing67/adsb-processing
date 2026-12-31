"""Retrospective field elevation from per-flight samples."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from datetime import datetime
from itertools import groupby
from statistics import median

from adsb_processing.airport_surface.runway.direction import DirectedAxis
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.timing.models import TimeFlight
from adsb_processing.surface_enrichment.shared.geometry import runway_time_point
from adsb_processing.utils.projection import MetricProjection


class HeightBaseline:
    """One vote per flight. Centred windows are only suitable for retrospective analysis."""

    def __init__(self, samples: Iterable[tuple[datetime, float]]) -> None:
        ordered = sorted((t.timestamp(), h) for t, h in samples)
        self.seconds = [t for t, _ in ordered]
        self.heights = [h for _, h in ordered]

    def at(self, hint: datetime | None) -> float | None:
        if hint is None:
            return None
        t = hint.timestamp()
        for radius in (3600, 7200):
            lo, hi = bisect_left(self.seconds, t - radius), bisect_right(self.seconds, t + radius)
            if hi - lo >= 5:
                return median(self.heights[lo:hi])
        return None


def height_sample(
    metric: MetricProjection, axis: DirectedAxis, flight: TimeFlight, fixes: Sequence[TimedFix]
) -> float | None:
    hint = flight.event.time
    if hint is None:
        return None
    arrival = flight.event.movement == "arrival"
    values = []
    for ts, group in groupby(fixes, key=lambda p: p.timestamp):
        unique = set(group)
        if len(unique) != 1 or abs((ts - hint).total_seconds()) > 420:
            continue
        p = unique.pop()
        if not p.altitude_m or not -330 <= p.altitude_m < 1150 or p.speed_kt is None:
            continue
        speed = p.speed_kt * 1.852
        if not (160 < speed < 290 if arrival else 120 < speed < 220):
            continue
        point = runway_time_point(axis, p, metric.project(p.longitude, p.latitude))
        if abs(point.lateral_m) <= 105 and (
            550 < point.along_m < 1200 if arrival else 520 < point.along_m < 1320
        ):
            values.append(p.altitude_m)
    return median(values) if values else None
