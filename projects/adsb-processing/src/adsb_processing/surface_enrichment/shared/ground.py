"""Common time-ordered ground observations for timing and pre-pair evidence."""

from collections.abc import Iterator, Sequence
from itertools import groupby

from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.timing.models import GroundPoint
from adsb_processing.utils.projection import XY, MetricProjection


def _ground_indices(fixes: Sequence[TimedFix]) -> Iterator[int]:
    # boundary.py:5-9 filters ground fixes before rejecting conflicting timestamps.
    for _, group in groupby(enumerate(fixes), key=lambda item: item[1].timestamp):
        valid = {
            p: index
            for index, p in group
            if not p.deleted
            and p.speed_kt is not None
            and 0 <= p.speed_kt * 1.852 <= 120
            and p.altitude_m is not None
            and -30 <= p.altitude_m <= 65
        }
        if len(valid) == 1:
            yield next(iter(valid.values()))


def _ground_point(fix: TimedFix, xy: XY) -> GroundPoint:
    return GroundPoint(fix.timestamp, xy, (fix.speed_kt or 0.0) * 1.852)


def ground_points(fixes: Sequence[TimedFix], projected: Sequence[XY]) -> list[GroundPoint]:
    """Select ground points from a track already projected for other evidence."""
    return [_ground_point(fixes[i], projected[i]) for i in _ground_indices(fixes)]


def project_ground_points(fixes: Sequence[TimedFix], metric: MetricProjection) -> list[GroundPoint]:
    """When only ground evidence is needed, project just the selected fixes."""
    selected = [fixes[i] for i in _ground_indices(fixes)]
    coords = metric.project_points(selected)
    return [_ground_point(p, xy) for p, xy in zip(selected, coords, strict=True)]
