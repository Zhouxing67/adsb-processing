"""Independent geometry checks for stop clusters at the stand end of a trajectory."""

from collections.abc import Mapping
from datetime import UTC
from itertools import pairwise
from math import dist, isfinite
from typing import Literal

from airport_surface import AirportGraph
from flight import Flight
from flight.timing.models import RawFix
from flight.turnaround import XY
from flight.turnaround.stops import StopCluster, StopConfig, StopPoint, find_stop_clusters
from path_map.engine.recovery import project_observations


def terminal_cluster(flight: Flight, graph: AirportGraph, config: StopConfig) -> StopCluster | None:
    """Never search back past a moving fix to find a more convenient parking location."""
    if flight.movement not in ("arrival", "departure"):
        raise ValueError("expected a flight with a known movement")
    points: list[StopPoint] = []
    projected = project_observations(graph, flight)
    for obs, xy in zip(flight.observations, projected, strict=True):
        speed = obs.groundspeed
        if speed is not None and (not isfinite(speed) or speed < 0):
            speed = None
        points.append(StopPoint(obs.timestamp, xy.x, xy.y, speed))
    return _terminal(points, flight.movement, config)


def cluster_from_fixes(
    fixes: list[RawFix],
    movement: Literal["arrival", "departure"],
    projected: list[XY],
    config: StopConfig,
) -> StopCluster | None:
    points = []
    for p, (x, y) in zip(fixes, projected, strict=True):
        if p.deleted:
            continue
        speed = p.speed
        if speed is not None and (not isfinite(speed) or speed < 0):
            speed = None
        points.append(StopPoint(p.timestamp.astimezone(UTC), x, y, speed))
    return _terminal(points, movement, config)


def _terminal(
    points: list[StopPoint], movement: Literal["arrival", "departure"], config: StopConfig
) -> StopCluster | None:
    # Timestamp equality alone cannot establish membership when fixes are tied.
    if not points or any(a.timestamp >= b.timestamp for a, b in pairwise(points)):
        return None
    clusters = find_stop_clusters(points, movement, config)
    if not clusters:
        return None
    if movement == "arrival":
        return clusters[-1] if clusters[-1].end == points[-1].timestamp else None
    return clusters[0] if clusters[0].start == points[0].timestamp else None


def cluster_support(
    cluster: StopCluster | None,
    stand: str,
    anchors: Mapping[str, XY],
    *,
    near_m: float,
    margin_m: float,
) -> str:
    """Assess an already selected cluster without using the label to choose a stop."""
    if cluster is None:
        return "no_terminal_cluster"
    center = cluster.x_m, cluster.y_m
    if stand not in anchors or (distance := dist(center, anchors[stand])) > near_m:
        return "outside_anchor"
    if any(dist(center, xy) < distance + margin_m for ref, xy in anchors.items() if ref != stand):
        return "ambiguous_anchor"
    if cluster.transition is None:
        return "near_only"
    return "near_transition"
