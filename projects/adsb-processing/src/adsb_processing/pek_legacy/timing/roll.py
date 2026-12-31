"""Directed centreline evidence from upstream/work/rwy.py:24–60, in projected metres."""

from collections.abc import Mapping, Sequence
from itertools import pairwise

from adsb_processing.flight.turnaround import XY

type Axis = tuple[XY, XY, float]
type Fix = tuple[float, float, float, float]
type Option = tuple[int, float, str, float, float, float, float]


def roll_evidence(
    axes: Mapping[str, Axis], fixes: Sequence[Fix], arrival: bool
) -> tuple[str, int | None]:
    """Return the method and signed offset of the runway-side limit for block_merge."""
    points = sorted({p for p in fixes if abs(p[0]) <= 240 and -100 <= p[3] <= 700})
    options: dict[str, Option] = {}
    # The project supplies both orientations, so use positive progress on each.
    for ref, ((x0, y0), (u, v), length) in axes.items():
        hits = []
        for t, x, y, altitude in points:
            x -= x0
            y -= y0
            along, cross = x * u + y * v, abs(y * u - x * v)
            if cross <= 95 and -9500 <= along <= length + 9500:
                hits.append((t, along, cross, altitude))
        for (t1, lo, q1, h1), (t2, hi, q2, h2) in pairwise(hits):
            dt, span = t2 - t1, hi - lo
            if not 1 <= dt <= 75 or span < 140 or not 14 <= span / dt <= 145:
                continue
            if arrival and (hi > length + 220 or lo < -9000 or (hi < -1000 and h2 > h1 + 30)):
                continue
            if not arrival and (lo < -200 or hi > length + 9000 or (lo > length and h2 < h1 - 30)):
                continue
            err, near = max(q1, q2), min(abs(t1), abs(t2))
            if (
                (0 <= lo <= length or 0 <= hi <= length)
                and min(h1, h2) <= 260
                and err <= 55
                and span >= 180
                and dt <= 50
            ):
                rank, method = 3, "centerline_roll"
            elif (
                err <= 90 and span >= 350 and near <= 170 and max(h1, h2) < 700 and span / dt >= 32
            ):
                rank, method = 2, "approach_extension" if arrival else "climb_extension"
            elif err <= 65 and near <= 140 and dt <= 40 and min(h1, h2) <= 220:
                rank, method = 1, "short_roll"
            else:
                continue
            item = (rank, span, method, err, dt, t1, t2)
            if ref not in options or item > options[ref]:
                options[ref] = item
    if len(options) != 1:
        return ("ambiguous" if options else "no_evidence"), None
    _, _, method, _, _, start, end = next(iter(options.values()))
    return method, int(start if arrival else end)
