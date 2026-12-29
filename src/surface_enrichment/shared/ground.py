"""Common time-ordered ground observations for timing and pre-pair evidence."""

from collections.abc import Sequence
from itertools import groupby

import numpy as np

from airport_surface import AirportGraph
from flight.models import TimedFix
from flight.timing.models import GroundPoint


def project_fixes(fixes: Sequence[TimedFix], graph: AirportGraph) -> list[tuple[float, float]]:
    """Project a flight's raw fixes in one vectorized pyproj call."""
    n = len(fixes)
    if not n:
        return []
    lons = np.fromiter((p.longitude for p in fixes), dtype=np.float64, count=n)
    lats = np.fromiter((p.latitude for p in fixes), dtype=np.float64, count=n)
    xs, ys = graph.project.transform(lons, lats)
    return list(zip(xs.tolist(), ys.tolist()))


def ground_points(
    fixes: list[TimedFix],
    graph: AirportGraph,
    *,
    projected: Sequence[tuple[float, float]] | None = None,
) -> list[GroundPoint]:
    # boundary.py:5-9 filters ground fixes before rejecting conflicting timestamps.
    selected: list[tuple[TimedFix, tuple[float, float] | None]] = []
    indexed = (
        zip(fixes, projected)
        if projected is not None
        else ((p, None) for p in fixes)
    )
    for _, group in groupby(indexed, key=lambda item: item[0].timestamp):
        valid: dict[TimedFix, tuple[float, float] | None] = {}
        for p, xy in group:
            if (
                not p.deleted
                and p.speed_kt is not None
                and 0 <= p.speed_kt * 1.852 <= 120
                and p.altitude_m is not None
                and -30 <= p.altitude_m <= 65
            ):
                valid[p] = xy
        if len(valid) != 1:
            continue
        p, xy = next(iter(valid.items()))
        selected.append((p, xy))
    if not selected:
        return []
    if projected is None:
        coords = project_fixes([p for p, _ in selected], graph)
        return [
            GroundPoint(p.timestamp, xy, (p.speed_kt or 0.0) * 1.852)
            for (p, _), xy in zip(selected, coords)
        ]
    return [
        GroundPoint(p.timestamp, xy, (p.speed_kt or 0.0) * 1.852)
        for p, xy in selected
        if xy is not None
    ]
