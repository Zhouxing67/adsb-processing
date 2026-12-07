"""Decoupled post-matching trajectory coverage and gap diagnostics."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from flight import Flight

from .engine.recovery import PointLike
from .path import EdgeId, Path

type EdgeXYLookup = Callable[[EdgeId], tuple[np.ndarray, np.ndarray] | None]

DEFAULT_COVERAGE_BUFFER_M = 50.0
_POINT_CHUNK_SIZE = 512


@dataclass(frozen=True, slots=True)
class PathCoverage:
    """Geometric support metrics comparing a matched path against raw flight observations."""

    coverage_ratio: float
    max_gap_m: float
    head_gap_m: float
    tail_gap_m: float
    supported_points: int
    total_points: int


def _projected_observation_xy(
    path: Path,
    flight: Flight,
    projected_observations: Sequence[PointLike] | None,
) -> tuple[np.ndarray, np.ndarray]:
    if projected_observations is not None:
        count = len(projected_observations)
        if count == 0:
            return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
        xs = np.fromiter((p.x for p in projected_observations), dtype=np.float64, count=count)
        ys = np.fromiter((p.y for p in projected_observations), dtype=np.float64, count=count)
        return xs, ys

    obs = flight.observations
    if not obs:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
    lons = [point.longitude for point in obs]
    lats = [point.latitude for point in obs]
    xs, ys = path.airport_graph.project.transform(lons, lats)
    return np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.float64)


def _projected_path_xy(
    path: Path,
    edge_xy_lookup: EdgeXYLookup | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    if edge_xy_lookup is not None:
        x_parts: list[np.ndarray] = []
        y_parts: list[np.ndarray] = []
        all_cached = True
        for idx, edge in enumerate(path.edges):
            cached = edge_xy_lookup(edge.id)
            if cached is None:
                all_cached = False
                break
            ex, ey = cached
            x_parts.append(ex if idx == 0 else ex[1:])
            y_parts.append(ey if idx == 0 else ey[1:])
        if all_cached and x_parts:
            return np.concatenate(x_parts), np.concatenate(y_parts)

    lons: list[float] = []
    lats: list[float] = []
    for idx, edge in enumerate(path.edges):
        coords = list(path.oriented_geometry(edge).coords)
        start = 0 if idx == 0 else 1
        for lon, lat in coords[start:]:
            lons.append(float(lon))
            lats.append(float(lat))
    if len(lons) < 2:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
    xs, ys = path.airport_graph.project.transform(lons, lats)
    return np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.float64)


def evaluate_path_coverage(
    path: Path,
    flight: Flight,
    *,
    buffer_m: float = DEFAULT_COVERAGE_BUFFER_M,
    projected_observations: Sequence[PointLike] | None = None,
    edge_xy_lookup: EdgeXYLookup | None = None,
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

    obs_x, obs_y = _projected_observation_xy(path, flight, projected_observations)
    total_points = int(obs_x.size)
    if not path.edges:
        return PathCoverage(
            coverage_ratio=0.0,
            max_gap_m=0.0,
            head_gap_m=0.0,
            tail_gap_m=0.0,
            supported_points=0,
            total_points=total_points,
        )

    path_x, path_y = _projected_path_xy(path, edge_xy_lookup)
    if path_x.size < 2:
        return PathCoverage(
            coverage_ratio=0.0,
            max_gap_m=0.0,
            head_gap_m=0.0,
            tail_gap_m=0.0,
            supported_points=0,
            total_points=total_points,
        )

    seg_x0 = path_x[:-1]
    seg_y0 = path_y[:-1]
    dx = path_x[1:] - seg_x0
    dy = path_y[1:] - seg_y0
    len_sq = dx * dx + dy * dy
    seg_len = np.hypot(dx, dy)
    cum_len = np.empty(seg_len.size + 1, dtype=np.float64)
    cum_len[0] = 0.0
    np.cumsum(seg_len, out=cum_len[1:])
    total_length = float(cum_len[-1])
    if total_length <= 0.0:
        return PathCoverage(
            coverage_ratio=0.0,
            max_gap_m=0.0,
            head_gap_m=0.0,
            tail_gap_m=0.0,
            supported_points=0,
            total_points=total_points,
        )

    if total_points == 0:
        return PathCoverage(
            coverage_ratio=0.0,
            max_gap_m=total_length,
            head_gap_m=total_length,
            tail_gap_m=total_length,
            supported_points=0,
            total_points=0,
        )

    safe_len_sq = np.where(len_sq > 0.0, len_sq, 1.0)
    nonzero_seg = len_sq > 0.0
    buffer_sq = buffer_m * buffer_m
    station_chunks: list[np.ndarray] = []

    for start in range(0, total_points, _POINT_CHUNK_SIZE):
        cx = obs_x[start : start + _POINT_CHUNK_SIZE]
        cy = obs_y[start : start + _POINT_CHUNK_SIZE]
        wx = cx[:, None] - seg_x0[None, :]
        wy = cy[:, None] - seg_y0[None, :]
        t = np.where(
            nonzero_seg[None, :],
            (wx * dx[None, :] + wy * dy[None, :]) / safe_len_sq[None, :],
            0.0,
        )
        np.clip(t, 0.0, 1.0, out=t)
        rx = wx - t * dx[None, :]
        ry = wy - t * dy[None, :]
        dist_sq = rx * rx + ry * ry
        best_seg = np.argmin(dist_sq, axis=1)
        rows = np.arange(cx.size)
        best_dist_sq = dist_sq[rows, best_seg]
        hit = best_dist_sq <= buffer_sq
        if np.any(hit):
            hit_rows = rows[hit]
            hit_segs = best_seg[hit]
            chunk_stations = cum_len[hit_segs] + t[hit_rows, hit_segs] * seg_len[hit_segs]
            np.clip(chunk_stations, 0.0, total_length, out=chunk_stations)
            station_chunks.append(chunk_stations)

    if not station_chunks:
        return PathCoverage(
            coverage_ratio=0.0,
            max_gap_m=total_length,
            head_gap_m=total_length,
            tail_gap_m=total_length,
            supported_points=0,
            total_points=total_points,
        )

    stations_arr = (
        station_chunks[0] if len(station_chunks) == 1 else np.concatenate(station_chunks)
    )
    stations_arr.sort()
    stations = stations_arr.tolist()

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
