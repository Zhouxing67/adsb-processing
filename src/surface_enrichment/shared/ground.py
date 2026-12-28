"""Common time-ordered ground observations for timing and pre-pair evidence."""

from itertools import groupby

from airport_surface import AirportGraph
from flight.timing.models import GroundPoint, RawFix


def ground_points(fixes: list[RawFix], graph: AirportGraph) -> list[GroundPoint]:
    # boundary.py:5-9 filters ground fixes before rejecting conflicting timestamps.
    points = []
    for _, group in groupby(fixes, key=lambda fix: fix.timestamp):
        valid = {
            p
            for p in group
            if not p.deleted
            and p.speed is not None
            and 0 <= p.speed * 1.852 <= 120
            and p.altitude is not None
            and -30 <= p.altitude <= 65
        }
        if len(valid) != 1:
            continue
        p = valid.pop()
        assert p.speed is not None
        xy = graph.project.transform(p.longitude, p.latitude)
        points.append(GroundPoint(p.timestamp, xy, p.speed * 1.852))
    return points
