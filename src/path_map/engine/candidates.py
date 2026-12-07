"""Spatially indexed candidate generation using pure-NumPy segment geometry."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from math import floor

import numpy as np
from shapely.geometry import LineString

from airport_surface import AirportGraph

from ..path import EdgeId
from .recovery import PointLike

ZERO_DISTANCE_TOLERANCE_M = 1e-9
_GRID_CELL_M = 100.0
_MAX_GRID_CELLS_PER_POINT = 64


@dataclass(frozen=True, slots=True)
class Candidate:
    """空间索引召回的无向候选边及其到观测点的 2D 距离。"""

    # 观测点在轨迹中的索引
    observation_index: int
    # 对应的 AirportGraph 无向边标识
    edge_id: EdgeId
    # 观测点到该边线段的 2D 欧氏距离（米）
    distance: float


def _point_to_segments_distance(
    px: np.ndarray,
    py: np.ndarray,
    x0: np.ndarray,
    y0: np.ndarray,
    dx: np.ndarray,
    dy: np.ndarray,
    len_sq: np.ndarray,
) -> np.ndarray:
    """Return exact 2D Euclidean distances from points ``(px, py)`` to segments."""
    wx = px - x0
    wy = py - y0
    safe_len_sq = np.where(len_sq > 0.0, len_sq, 1.0)
    t = np.where(len_sq > 0.0, (wx * dx + wy * dy) / safe_len_sq, 0.0)
    np.clip(t, 0.0, 1.0, out=t)
    return np.hypot(wx - t * dx, wy - t * dy)


class CandidateIndex:
    """Projected edge geometries and pure-NumPy segment index; built once per matcher."""

    def __init__(self, airport_graph: AirportGraph) -> None:
        self.airport_graph = airport_graph
        self.edge_ids: list[EdgeId] = []
        self.lines: list[LineString] = []
        self._projected_edge_xy: dict[EdgeId, tuple[np.ndarray, np.ndarray]] = {}
        seg_x0: list[float] = []
        seg_y0: list[float] = []
        seg_x1: list[float] = []
        seg_y1: list[float] = []
        seg_edge_idx: list[int] = []

        for u, v, key in airport_graph.graph.edges(keys=True):
            if u == v:
                continue
            line = airport_graph.project_shape(airport_graph.oriented_edge_geometry(u, v, key))
            if line.is_empty or line.length <= ZERO_DISTANCE_TOLERANCE_M:
                continue
            edge_idx = len(self.edge_ids)
            self.edge_ids.append((u, v, key))
            self.lines.append(line)
            coords = list(line.coords)
            xs = np.fromiter((float(c[0]) for c in coords), dtype=np.float64, count=len(coords))
            ys = np.fromiter((float(c[1]) for c in coords), dtype=np.float64, count=len(coords))
            self._projected_edge_xy[(u, v, key)] = (xs, ys)
            self._projected_edge_xy[(v, u, key)] = (xs[::-1].copy(), ys[::-1].copy())
            for (ax, ay), (bx, by) in zip(coords, coords[1:]):
                seg_x0.append(float(ax))
                seg_y0.append(float(ay))
                seg_x1.append(float(bx))
                seg_y1.append(float(by))
                seg_edge_idx.append(edge_idx)

        if not self.lines:
            raise ValueError("Airport graph has no non-empty edge geometries")

        self._seg_x0 = np.asarray(seg_x0, dtype=np.float64)
        self._seg_y0 = np.asarray(seg_y0, dtype=np.float64)
        x1 = np.asarray(seg_x1, dtype=np.float64)
        y1 = np.asarray(seg_y1, dtype=np.float64)
        self._seg_dx = x1 - self._seg_x0
        self._seg_dy = y1 - self._seg_y0
        self._seg_len_sq = self._seg_dx * self._seg_dx + self._seg_dy * self._seg_dy
        self._seg_edge_idx = np.asarray(seg_edge_idx, dtype=np.intp)
        self._seg_min_x = np.minimum(self._seg_x0, x1)
        self._seg_max_x = np.maximum(self._seg_x0, x1)
        self._seg_min_y = np.minimum(self._seg_y0, y1)
        self._seg_max_y = np.maximum(self._seg_y0, y1)
        self._grid = self._build_grid()

    def _build_grid(self) -> dict[tuple[int, int], tuple[int, ...]]:
        """Index segment IDs into uniform 2D grid cells covering each segment's bbox."""
        inv_cell = 1.0 / _GRID_CELL_M
        buckets: dict[tuple[int, int], list[int]] = {}
        min_xs = self._seg_min_x.tolist()
        max_xs = self._seg_max_x.tolist()
        min_ys = self._seg_min_y.tolist()
        max_ys = self._seg_max_y.tolist()
        for seg_idx in range(len(min_xs)):
            cx0 = floor(min_xs[seg_idx] * inv_cell)
            cx1 = floor(max_xs[seg_idx] * inv_cell)
            cy0 = floor(min_ys[seg_idx] * inv_cell)
            cy1 = floor(max_ys[seg_idx] * inv_cell)
            for cx in range(cx0, cx1 + 1):
                for cy in range(cy0, cy1 + 1):
                    buckets.setdefault((cx, cy), []).append(seg_idx)
        return {cell: tuple(indices) for cell, indices in buckets.items()}

    def _candidate_segments_for_point(self, px: float, py: float, radius: float) -> np.ndarray:
        inv_cell = 1.0 / _GRID_CELL_M
        cx0 = floor((px - radius) * inv_cell)
        cx1 = floor((px + radius) * inv_cell)
        cy0 = floor((py - radius) * inv_cell)
        cy1 = floor((py + radius) * inv_cell)
        if (cx1 - cx0 + 1) * (cy1 - cy0 + 1) > _MAX_GRID_CELLS_PER_POINT:
            mask = (
                (self._seg_max_x >= px - radius)
                & (self._seg_min_x <= px + radius)
                & (self._seg_max_y >= py - radius)
                & (self._seg_min_y <= py + radius)
            )
            return np.flatnonzero(mask)
        grid = self._grid
        if cx0 == cx1 and cy0 == cy1:
            cell_segs = grid.get((cx0, cy0))
            return np.asarray(cell_segs, dtype=np.intp) if cell_segs else np.empty(0, dtype=np.intp)
        hit_set: set[int] = set()
        for cx in range(cx0, cx1 + 1):
            for cy in range(cy0, cy1 + 1):
                cell_segs = grid.get((cx, cy))
                if cell_segs:
                    hit_set.update(cell_segs)
        if not hit_set:
            return np.empty(0, dtype=np.intp)
        return np.fromiter(hit_set, dtype=np.intp, count=len(hit_set))

    def iter_edges(self) -> Iterator[tuple[EdgeId, LineString]]:
        """Yield ``(edge_id, projected_line)`` pairs for all indexed undirected edges."""
        return zip(self.edge_ids, self.lines, strict=True)

    def projected_edge_xy(self, edge: EdgeId) -> tuple[np.ndarray, np.ndarray] | None:
        """Return pre-projected ``(xs, ys)`` arrays for a directed edge, if indexed."""
        return self._projected_edge_xy.get(edge)

    def candidates(
        self, observation_index: int, point: PointLike, radius: float, maximum: int
    ) -> list[Candidate]:
        px = float(point.x)
        py = float(point.y)
        seg_indices = self._candidate_segments_for_point(px, py, radius)
        if seg_indices.size == 0:
            return []
        distances = _point_to_segments_distance(
            np.full(seg_indices.size, px, dtype=np.float64),
            np.full(seg_indices.size, py, dtype=np.float64),
            self._seg_x0[seg_indices],
            self._seg_y0[seg_indices],
            self._seg_dx[seg_indices],
            self._seg_dy[seg_indices],
            self._seg_len_sq[seg_indices],
        )
        best_by_edge: dict[int, float] = {}
        for seg_edge, dist in zip(self._seg_edge_idx[seg_indices].tolist(), distances.tolist()):
            if dist <= radius:
                prev = best_by_edge.get(seg_edge)
                if prev is None or dist < prev:
                    best_by_edge[seg_edge] = dist
        if not best_by_edge:
            return []
        scored = sorted((dist, edge_idx) for edge_idx, dist in best_by_edge.items())
        edge_ids = self.edge_ids
        return [
            Candidate(observation_index, edge_ids[edge_idx], dist)
            for dist, edge_idx in scored[:maximum]
        ]

    def candidates_batch(
        self, points: Sequence[PointLike], radius: float, maximum: int
    ) -> list[list[Candidate]]:
        """Query nearest edge candidates for all points in one vectorized NumPy pass."""
        num_points = len(points)
        if num_points == 0:
            return []

        pxs = [float(p.x) for p in points]
        pys = [float(p.y) for p in points]
        obs_chunks: list[np.ndarray] = []
        seg_chunks: list[np.ndarray] = []
        for obs_idx, (px, py) in enumerate(zip(pxs, pys)):
            segs = self._candidate_segments_for_point(px, py, radius)
            if segs.size > 0:
                obs_chunks.append(np.full(segs.size, obs_idx, dtype=np.intp))
                seg_chunks.append(segs)

        if not obs_chunks:
            return [[] for _ in range(num_points)]

        obs_indices = np.concatenate(obs_chunks)
        seg_indices = np.concatenate(seg_chunks)
        px_arr = np.asarray(pxs, dtype=np.float64)[obs_indices]
        py_arr = np.asarray(pys, dtype=np.float64)[obs_indices]
        distances = _point_to_segments_distance(
            px_arr,
            py_arr,
            self._seg_x0[seg_indices],
            self._seg_y0[seg_indices],
            self._seg_dx[seg_indices],
            self._seg_dy[seg_indices],
            self._seg_len_sq[seg_indices],
        )

        # Keep exact minimum distance per (observation, edge) within radius.
        within = np.flatnonzero(distances <= radius)
        if within.size == 0:
            return [[] for _ in range(num_points)]

        grouped: list[dict[int, float]] = [{} for _ in range(num_points)]
        for obs_idx, edge_idx, dist in zip(
            obs_indices[within].tolist(),
            self._seg_edge_idx[seg_indices[within]].tolist(),
            distances[within].tolist(),
        ):
            bucket = grouped[obs_idx]
            prev = bucket.get(edge_idx)
            if prev is None or dist < prev:
                bucket[edge_idx] = dist

        edge_ids = self.edge_ids
        result: list[list[Candidate]] = []
        for obs_idx, bucket in enumerate(grouped):
            if not bucket:
                result.append([])
                continue
            scored = sorted((dist, edge_idx) for edge_idx, dist in bucket.items())
            result.append(
                [
                    Candidate(obs_idx, edge_ids[edge_idx], dist)
                    for dist, edge_idx in scored[:maximum]
                ]
            )
        return result
