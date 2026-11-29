"""Spatially indexed candidate generation."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import numpy as np
import shapely
from shapely import STRtree
from shapely.geometry import LineString, Point

from airport_surface import AirportGraph

from .path import EdgeId

ZERO_DISTANCE_TOLERANCE_M = 1e-9


@dataclass(frozen=True, slots=True)
class Candidate:
    """空间索引召回的无向候选边及其到观测点的 2D 距离。"""

    # 观测点在轨迹中的索引
    observation_index: int
    # 对应的 AirportGraph 无向边标识
    edge_id: EdgeId
    # 观测点到该边线段的 2D 欧氏距离（米）
    distance: float


class CandidateIndex:
    """Projected edge geometries and their STRtree; built once per matcher."""

    def __init__(self, airport_graph: AirportGraph) -> None:
        self.airport_graph = airport_graph
        self.edge_ids: list[EdgeId] = []
        self.lines: list[LineString] = []
        for u, v, key in airport_graph.graph.edges(keys=True):
            if u == v:
                continue
            line = airport_graph.project_shape(airport_graph.oriented_edge_geometry(u, v, key))
            if line.is_empty or line.length <= ZERO_DISTANCE_TOLERANCE_M:
                continue
            self.edge_ids.append((u, v, key))
            self.lines.append(line)
        if not self.lines:
            raise ValueError("Airport graph has no non-empty edge geometries")
        self._lines_array = np.array(self.lines, dtype=object)
        self.tree = STRtree(self.lines)

    def iter_edges(self) -> Iterator[tuple[EdgeId, LineString]]:
        """Yield ``(edge_id, projected_line)`` pairs for all indexed undirected edges."""
        return zip(self.edge_ids, self.lines, strict=True)

    def candidates(
        self, observation_index: int, point: Point, radius: float, maximum: int
    ) -> list[Candidate]:
        indices = self.tree.query(point, predicate="dwithin", distance=radius)
        if len(indices) == 0:
            return []
        distances = shapely.distance(point, self._lines_array[indices])
        scored = [
            (float(dist), int(idx))
            for idx, dist in zip(indices.tolist(), distances.tolist())
            if dist <= radius
        ]
        scored.sort()
        edge_ids = self.edge_ids
        return [
            Candidate(observation_index, edge_ids[index], distance)
            for distance, index in scored[:maximum]
        ]

    def candidates_batch(
        self, points: Sequence[Point], radius: float, maximum: int
    ) -> list[list[Candidate]]:
        """Query nearest edge candidates for all points in one vectorized STRtree pass."""
        num_points = len(points)
        if num_points == 0:
            return []

        # 1. Batch spatial query: collect all (observation_idx, edge_idx) hits within radius.
        points_array = np.array(points, dtype=object)
        pairs = self.tree.query(points_array, predicate="dwithin", distance=radius)

        # 2. Vectorized exact distance computation and bucketing per observation.
        grouped: list[list[tuple[float, int]]] = [[] for _ in range(num_points)]
        if pairs.shape[1] > 0:
            obs_indices = pairs[0]
            line_indices = pairs[1]
            distances = shapely.distance(points_array[obs_indices], self._lines_array[line_indices])
            for obs_idx, line_idx, dist in zip(
                obs_indices.tolist(), line_indices.tolist(), distances.tolist()
            ):
                if dist <= radius:
                    grouped[obs_idx].append((dist, line_idx))

        # 3. Sort each observation's bucket by distance and keep Top-K candidates.
        edge_ids = self.edge_ids
        result: list[list[Candidate]] = []
        for obs_idx, scored in enumerate(grouped):
            if not scored:
                result.append([])
                continue
            scored.sort()
            result.append(
                [
                    Candidate(obs_idx, edge_ids[line_idx], dist)
                    for dist, line_idx in scored[:maximum]
                ]
            )
        return result
