"""Continuous runs of fixes supporting one runway direction."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import groupby
from math import dist, isfinite

from .runway_direction import RunwayAxis
from .runway_evidence import RunwayEvidenceConfig, RunwayFix, assess_runways


@dataclass(frozen=True, slots=True)
class RunwaySegment:
    runway_ref: str
    start: datetime
    end: datetime
    count: int
    speed_change_kt: float


def runway_segments(
    axes: Sequence[RunwayAxis],
    points: Sequence[RunwayFix],
    config: RunwayEvidenceConfig = RunwayEvidenceConfig(),
    *,
    max_gap_s: float = 30,
) -> tuple[RunwaySegment, ...]:
    """Split at conflicts, unsupported fixes, direction changes, gaps and implausible jumps."""
    if not isfinite(max_gap_s) or max_gap_s <= 0 or config.min_support_points < 2:
        raise ValueError("positive gap and at least two fixes required")
    by_ref = {ref: a for a in axes for ref in (a.forward, a.reverse)}
    single = replace(config, min_support_points=1)
    runs: list[RunwaySegment] = []
    current: list[RunwayFix] = []
    ref = ""

    def finish() -> None:
        if len(current) >= config.min_support_points:
            first, last = current[0], current[-1]
            assert first.speed_kt is not None and last.speed_kt is not None
            runs.append(
                RunwaySegment(
                    ref,
                    first.timestamp,
                    last.timestamp,
                    len(current),
                    last.speed_kt - first.speed_kt,
                )
            )
        current.clear()

    def instant(p: RunwayFix) -> datetime:
        return p.timestamp.astimezone(UTC)

    for ts, fixes in groupby(sorted(points, key=instant), instant):
        group = list(fixes)
        hits = [e.runway_ref for e in assess_runways(axes, group, single) if e.forward_count]
        if len(hits) != 1:
            finish()
            continue
        point = replace(group[0], timestamp=ts)
        direction = hits[0]
        if current:
            prev = current[-1]
            axis = by_ref[direction]
            dt = (ts - prev.timestamp).total_seconds()
            a, b = (prev.x_m, prev.y_m), (point.x_m, point.y_m)
            sign = 1 if direction == axis.forward else -1
            assert prev.speed_kt is not None and point.speed_kt is not None
            expected = (prev.speed_kt + point.speed_kt) * 0.5 * (1852 / 3600) * dt
            if (
                ref != direction
                or dt > max_gap_s
                or sign * (axis.position(b) - axis.position(a)) <= 0
                or abs(dist(a, b) - expected) > 45 + 0.5 * expected
            ):
                finish()
        ref = direction
        current.append(point)
    finish()
    return tuple(runs)
