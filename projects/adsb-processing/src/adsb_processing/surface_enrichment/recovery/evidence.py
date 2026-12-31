"""Assess runway direction and segment support before replay or OD writeback."""

from collections.abc import Sequence

from adsb_processing.airport_surface.runway.direction import RunwayAxis
from adsb_processing.airport_surface.runway.evidence import (
    RunwayEvidenceConfig,
    RunwayFix,
    assess_runways,
)
from adsb_processing.airport_surface.runway.segments import RunwaySegment
from adsb_processing.flight.recovery.runway_reader import RunwayRow
from adsb_processing.utils.projection import MetricProjection


def project_fix(metric: MetricProjection, row: RunwayRow) -> RunwayFix:
    """Assume true track clockwise from north. Convert to the local grid bearing."""
    if row.timestamp is None or row.lon is None or row.lat is None:
        raise ValueError("missing observation")
    x, y = metric.project(row.lon, row.lat)
    track = row.track
    if track is not None:
        track -= metric.meridian_convergence(row.lon, row.lat)
    return RunwayFix(row.timestamp, x, y, row.speed, track)


def audit_direction(
    axes: Sequence[RunwayAxis], points: Sequence[RunwayFix], flight: RunwayRow
) -> tuple[str | None, str]:
    """Compare a geometric hit with an intentionally strict time and speed check."""
    config = RunwayEvidenceConfig()
    hits = [e for e in assess_runways(axes, points, config) if e.lateral_err_m is not None]
    if not hits:
        return None, "insufficient"
    if len(hits) > 1:
        return None, "ambiguous"
    hit = hits[0]
    ref = hit.runway_ref
    fast = sorted(
        {p for p in points if p.speed_kt is not None and p.speed_kt >= config.min_speed_kt},
        key=lambda p: p.timestamp,
    )
    if hit.forward_count != len(fast):
        return ref, "mixed"
    axis = next(a for a in axes if ref in (a.forward, a.reverse))
    sign = 1 if ref == axis.forward else -1
    stations = [sign * axis.position((p.x_m, p.y_m)) for p in fast]
    if any(b <= a for a, b in zip(stations, stations[1:])):
        return ref, "backtrack"
    first, last = fast[0], fast[-1]
    if (last.timestamp - first.timestamp).total_seconds() > 75:
        return ref, "long_span"
    if (
        flight.event is None
        or max(abs((p.timestamp - flight.event).total_seconds()) for p in (first, last)) > 600
    ):
        return ref, "off_time"
    assert first.speed_kt is not None and last.speed_kt is not None
    change = (last.speed_kt - first.speed_kt) * (1 if flight.movement == "departure" else -1)
    return ref, "consistent" if change >= 10 else "opposite" if change <= -10 else "flat"


def segment_candidate(runs: Sequence[RunwaySegment], flight: RunwayRow) -> tuple[str | None, str]:
    if not runs:
        return None, "none"
    if len(runs) != 1:
        return None, "multiple"
    run = runs[0]
    if (
        flight.event is None
        or max(abs((ts - flight.event).total_seconds()) for ts in (run.start, run.end)) > 600
    ):
        return None, "off_time"
    if (run.end - run.start).total_seconds() > 75:
        return None, "long"
    delta = run.speed_change_kt * (1 if flight.movement == "departure" else -1)
    if delta < 10:
        return None, "opposite" if delta <= -10 else "flat"
    return run.runway_ref, "supported"
