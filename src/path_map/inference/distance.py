"""Bidirectional flight-to-flight distance in projected metres (July route_dist.c:4–40)."""

from collections.abc import Sequence
from typing import NamedTuple

import numpy as np
from numba.typed import List
from numpy.typing import NDArray

from ._distance_numba import scan, scan_many

type TrackPoints = Sequence[Sequence[float]]
type FloatArray = NDArray[np.float64]


class PreparedTrack(NamedTuple):
    """Precomputed planar coordinates and segment geometry for fast distance queries."""

    xy: FloatArray
    vx: FloatArray
    vy: FloatArray
    dd: FloatArray
    inv_dd: FloatArray
    seg_ok: NDArray[np.bool_]
    finite_xy: bool


def prepare_track(track: TrackPoints) -> PreparedTrack:
    """Prepare nonempty [seconds, x_m, y_m, ...] rows in supplied order."""
    arr = np.asarray(track, dtype=np.float64)
    xy = np.ascontiguousarray(arr[:, 1:3])
    if len(arr) >= 2:
        diff = np.diff(xy, axis=0)
        vx = np.ascontiguousarray(diff[:, 0])
        vy = np.ascontiguousarray(diff[:, 1])
        dd = vx * vx + vy * vy
        inv_dd = np.where(dd > 0, 1.0 / np.where(dd > 0, dd, 1.0), 0.0)
        seg_ok = (dd <= 480**2) & (dd >= 25) & (np.abs(np.diff(arr[:, 0])) <= 135)
    else:
        empty = np.empty(0, dtype=np.float64)
        vx = vy = dd = inv_dd = empty
        seg_ok = np.empty(0, dtype=bool)
    return PreparedTrack(xy, vx, vy, dd, inv_dd, seg_ok, bool(np.isfinite(xy).all()))


def directed_numpy(a: PreparedTrack, b: PreparedTrack) -> list[float]:
    """route_dist.c:4–31. Exact tie-breaking without allocating an interleaved (n, 2m) matrix."""
    n, m = len(a.xy), len(b.xy)
    dx = a.xy[:, 0:1] - b.xy[:, 0]
    dy = a.xy[:, 1:2] - b.xy[:, 1]
    pt_d2 = dx * dx + dy * dy
    pt_idx = pt_d2.argmin(axis=1)
    rows = np.arange(n)
    pt_min = pt_d2[rows, pt_idx]

    if m >= 2:
        x, y = dx[:, :-1], dy[:, :-1]
        proj = x * b.vx + y * b.vy
        valid = b.seg_ok & (proj > 0) & (proj < b.dd)
        h = proj * b.inv_dd
        ux = x - h * b.vx
        uy = y - h * b.vy
        seg_d2 = np.where(valid, ux * ux + uy * uy + 0.008 * b.dd * h * (1.0 - h), np.inf)
        seg_idx = seg_d2.argmin(axis=1)
        seg_min = seg_d2[rows, seg_idx]
        use_seg = (seg_min < pt_min) | ((seg_min == pt_min) & (seg_idx < pt_idx))
        best_d2 = np.where(use_seg, seg_min, pt_min)
        e = np.sqrt(best_d2)
        covered = e <= 100.0
        cov_rows = np.flatnonzero(covered)
        cov_seg = use_seg[cov_rows]
        pos = np.where(cov_seg, seg_idx[cov_rows], pt_idx[cov_rows]).astype(np.float64)
        if np.any(cov_seg):
            seg_rows = cov_rows[cov_seg]
            pos[cov_seg] += h[seg_rows, seg_idx[seg_rows]]
    else:
        e = np.sqrt(pt_min)
        covered = e <= 100.0
        pos = pt_idx[covered].astype(np.float64)

    denom = max(1, m - 1)
    if len(pos) >= 2:
        span = float(pos.max() - pos.min()) / denom
        back = float(np.maximum(0.0, pos[:-1] - pos[1:] - 1.0).sum()) / denom
    else:
        span = 0.0
        back = 0.0
    return [
        float(np.minimum(e, 320.0).sum()) / n,
        len(pos) / n,
        span,
        back,
        float(e.max()),
    ]


def directed_prepared(a: PreparedTrack, b: PreparedTrack) -> list[float]:
    # NumPy argmin has special NaN semantics. Preserve them for non-finite inputs.
    if not a.finite_xy or not b.finite_xy:
        return directed_numpy(a, b)
    errors, hits, span, back, peak = scan(a.xy, b.xy, b.vx, b.vy, b.dd, b.inv_dd, b.seg_ok)
    # Keep NumPy's float64 reduction order even for long tracks.
    n = len(a.xy)
    denom = max(1, len(b.xy) - 1)
    return [float(errors.sum()) / n, hits / n, span / denom, float(back.sum()) / denom, peak]


def distance_prepared(a: PreparedTrack, b: PreparedTrack) -> list[float]:
    """Return mean capped error, coverage, span, backtracking and peak error, A→B then B→A."""
    return directed_prepared(a, b) + directed_prepared(b, a)


class DistanceIndex:
    """Keep donor arrays in a Numba list once, gathering only ordered indices per query."""

    def __init__(self) -> None:
        self._positions: dict[int, int] = {}
        self._tracks = List()

    def add(self, key: int, track: PreparedTrack) -> None:
        if key in self._positions:
            self._tracks[self._positions[key]] = track
            return
        self._positions[key] = len(self._positions)
        self._tracks.append(track)

    def __contains__(self, key: int) -> bool:
        return key in self._positions

    def distances(self, target: PreparedTrack, keys: list[int]) -> FloatArray:
        if not keys:
            return np.empty((0, 10), dtype=np.float64)
        indices = np.asarray([self._positions[k] for k in keys], dtype=np.intp)
        if target.finite_xy and len(target.xy) <= 128:
            results, fallback = scan_many(target, self._tracks, indices)
        else:
            results = np.empty((len(keys), 10), dtype=np.float64)
            fallback = range(len(keys))
        for row in fallback:
            results[row] = distance_prepared(target, self._tracks[int(indices[row])])
        return results


def directed(a: TrackPoints, b: TrackPoints) -> list[float]:
    """route_dist.c:4–31. Interleave points and projections for strict-first ties."""
    return directed_prepared(prepare_track(a), prepare_track(b))


def distance(a: TrackPoints, b: TrackPoints) -> list[float]:
    return distance_prepared(prepare_track(a), prepare_track(b))
