"""Single missing stand in upstream/work/turn.py:18-51."""

from math import dist

from adsb_processing.flight.turnaround import XY, Event


def stand_rule(arr: Event, dep: Event, gap: float, anchor: XY | None) -> str:
    left, right = arr.block, dep.block
    dwell = None
    if left and right and left.time and right.time:
        dwell = (right.time - left.time).total_seconds() / 60
        if dwell < 5:
            return "short_dwell"
        if (
            left.anchor
            and right.anchor
            and dist(left.anchor, right.anchor) > 150
            and left.end_kmh is not None
            and left.end_kmh <= 3.71
            and right.end_kmh is not None
            and right.end_kmh <= 3.71
        ):
            return "separated_stops"
    if not 0 < (gap if dwell is None else dwell) <= 180:
        return "long_interval"
    target = dep if arr.stand else arr
    stop = target.block
    if (
        anchor
        and stop
        and stop.time
        and stop.anchor
        and stop.method in ("archive_transition", "transition", "stop_near_stand")
        and dist(stop.anchor, anchor) > 95
    ):
        return "position_conflict"
    return "block_3h" if dwell is not None else "event_3h"
