"""Decoupled post-matching trajectory coverage and gap diagnostics."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from shapely.geometry import Point

from flight import Flight

from .path import Path
from .recovery import project_observations

DEFAULT_COVERAGE_BUFFER_M = 50.0


@dataclass(frozen=True, slots=True)
class PathCoverage:
    """Geometric support metrics comparing a matched path against raw flight observations."""

    coverage_ratio: float
    max_gap_m: float
    head_gap_m: float
    tail_gap_m: float
    supported_points: int
    total_points: int


def evaluate_path_coverage(
    path: Path,
    flight: Flight,
    *,
    buffer_m: float = DEFAULT_COVERAGE_BUFFER_M,
    projected_observations: Sequence[Point] | None = None,
) -> PathCoverage:
    """Evaluate how well ``flight`` observations geometrically cover ``path``.

    Pure post-processing helper decoupled from ``Matcher``:
    - Projects ``path`` and ``flight`` into the airport graph's metric plane.
    - Retains observations within ``buffer_m`` laterally of ``path``.
    - Computes ``head_gap_m``, ``tail_gap_m``, ``max_gap_m`` (worst gap across head,
      interior, and tail), and ``coverage_ratio`` (union of ``[s - buffer_m, s + buffer_m]``
      clamped to ``[0, total_length]`` divided by ``total_length``).
    """
    if buffer_m <= 0:
        raise ValueError("buffer_m must be positive")

    points = (
        list(projected_observations)
        if projected_observations is not None
        else project_observations(path.airport_graph, flight)
    )
    total_points = len(points)
    if not path.edges:
        return PathCoverage(
            coverage_ratio=0.0,
            max_gap_m=0.0,
            head_gap_m=0.0,
            tail_gap_m=0.0,
            supported_points=0,
            total_points=total_points,
        )

    projected_line = path.airport_graph.project_shape(path.geometry)
    total_length = float(projected_line.length)
    if total_length <= 0.0:
        return PathCoverage(
            coverage_ratio=0.0,
            max_gap_m=0.0,
            head_gap_m=0.0,
            tail_gap_m=0.0,
            supported_points=0,
            total_points=total_points,
        )

    stations: list[float] = []
    for point in points:
        if float(projected_line.distance(point)) <= buffer_m:
            station = float(projected_line.project(point))
            stations.append(max(0.0, min(total_length, station)))

    if not stations:
        return PathCoverage(
            coverage_ratio=0.0,
            max_gap_m=total_length,
            head_gap_m=total_length,
            tail_gap_m=total_length,
            supported_points=0,
            total_points=total_points,
        )

    stations.sort()
    head_gap_m = stations[0]
    tail_gap_m = max(0.0, total_length - stations[-1])
    interior_gap_m = max(
        (stations[idx + 1] - stations[idx] for idx in range(len(stations) - 1)),
        default=0.0,
    )
    max_gap_m = max(head_gap_m, interior_gap_m, tail_gap_m)

    # Merge [s - buffer_m, s + buffer_m] intervals in O(k) over sorted stations.
    covered_length = 0.0
    cur_start = max(0.0, stations[0] - buffer_m)
    cur_end = min(total_length, stations[0] + buffer_m)
    for station in stations[1:]:
        lo = max(0.0, station - buffer_m)
        hi = min(total_length, station + buffer_m)
        if lo <= cur_end:
            if hi > cur_end:
                cur_end = hi
        else:
            covered_length += cur_end - cur_start
            cur_start, cur_end = lo, hi
    covered_length += cur_end - cur_start

    coverage_ratio = max(0.0, min(1.0, covered_length / total_length))
    return PathCoverage(
        coverage_ratio=coverage_ratio,
        max_gap_m=max_gap_m,
        head_gap_m=head_gap_m,
        tail_gap_m=tail_gap_m,
        supported_points=len(stations),
        total_points=total_points,
    )
