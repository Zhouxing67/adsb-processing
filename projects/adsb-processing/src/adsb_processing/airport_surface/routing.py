"""Directed dual line-graph routing with local turn-angle constraints."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import lru_cache

import networkx as nx
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra as csgraph_dijkstra
from shapely.geometry import LineString

from .geometry import Tangent, edge_end_tangents, turn_angle_between_tangents
from .identifiers import EdgeId, NodeId
from .models import canonical_edge_id
from .routing_rules import RoutingRules
from .routing_types import (
    DirectedEdge,
    DirectedEdgeId,
    Movement,
    ProjectedEdges,
    ProjectedPoint,
    RoutingConfig,
)

ANGLE_COMPARISON_TOLERANCE_DEG = 1e-9


@dataclass(frozen=True, slots=True)
class _EdgeGeometry:
    """Directed edge endpoints and end-tangents precomputed for turn-angle pruning."""

    start: ProjectedPoint
    end: ProjectedPoint
    start_tangent: Tangent
    end_tangent: Tangent

    @classmethod
    def from_line(cls, line: LineString, sample_m: float) -> _EdgeGeometry:
        start_vec, end_vec = edge_end_tangents(line, sample_m)
        x0, y0 = line.coords[0][:2]
        x1, y1 = line.coords[-1][:2]
        return cls(
            start=ProjectedPoint(float(x0), float(y0)),
            end=ProjectedPoint(float(x1), float(y1)),
            start_tangent=start_vec,
            end_tangent=end_vec,
        )

    def reversed(self) -> _EdgeGeometry:
        return _EdgeGeometry(
            start=self.end,
            end=self.start,
            start_tangent=(-self.end_tangent[0], -self.end_tangent[1]),
            end_tangent=(-self.start_tangent[0], -self.start_tangent[1]),
        )


class RoutingGraph:
    """有向对偶线图路由：封装有向边顶点化、局部切线转角剪枝与带缓存的最短路计算。"""

    def __init__(
        self,
        edges: ProjectedEdges,
        config: RoutingConfig = RoutingConfig(),
        *,
        movement: Movement | None = None,
        rules: RoutingRules | None = None,
        geometry: dict[EdgeId, _EdgeGeometry] | None = None,
    ) -> None:
        if (rules is None) != (movement is None):
            raise ValueError("Movement and rules must be supplied together")
        self.movement = movement
        self.rules = rules
        self.max_turn_angle_deg = config.max_turn_angle_deg
        self.tangent_sample_m = config.tangent_sample_m

        self.lengths: dict[DirectedEdgeId, float] = {}
        self.outgoing: dict[NodeId, list[DirectedEdgeId]] = {}
        self._directed_edges: dict[DirectedEdgeId, DirectedEdge] = {}
        self._geoms: dict[DirectedEdgeId, _EdgeGeometry] = {}

        self._register_directed_edges(edges, geometry)
        self.available_edges = frozenset(canonical_edge_id(e) for e in self.lengths)

        self.parking_edges = frozenset(
            e
            for e in self.available_edges
            if rules is not None and rules.edges[e].effective == "parking_position"
        )

        # 2. Build the turn-pruned dual DiGraph and matching CSR adjacency matrix.
        self._edge_list: list[DirectedEdgeId] = list(self.lengths)
        self._edge_to_idx: dict[DirectedEdgeId, int] = {
            edge: idx for idx, edge in enumerate(self._edge_list)
        }
        self.graph, self._csr = self._build_dual_graph()

        # 3. Prepare lazy single-source distance cache and leak-free route-tail LRU cache.
        self._dist_rows: list[np.ndarray | None] = [None] * len(self._edge_list)
        self._route_tail = self._build_route_tail_cache()

    # ------------------------------------------------------------------
    # Construction helpers
    # ------------------------------------------------------------------

    def _register_directed_edges(
        self, edges: ProjectedEdges, geometry: dict[EdgeId, _EdgeGeometry] | None
    ) -> None:
        for edge, line in edges:
            u, v, key = edge
            length = line.length
            reverse: DirectedEdgeId = (v, u, key)
            geom = (
                geometry[edge]
                if geometry is not None
                else _EdgeGeometry.from_line(line, self.tangent_sample_m)
            )
            allowed = (edge, reverse)
            if self.rules is not None and self.movement is not None:
                allowed = self.rules.edges[edge].directions(self.movement)
            for directed in allowed:
                self.lengths[directed] = length
                self._geoms[directed] = geom if directed == edge else geom.reversed()

        for edge in self.lengths:
            self._directed_edges[edge] = DirectedEdge(*edge)
            self.outgoing.setdefault(edge[0], []).append(edge)

    def _build_dual_graph(self) -> tuple[nx.DiGraph, csr_matrix]:
        graph = nx.DiGraph()
        graph.add_nodes_from(self._edge_list)

        # Collect COO triplets (row, col, weight) in parallel with NetworkX edges.
        csr_rows: list[int] = []
        csr_cols: list[int] = []
        csr_data: list[float] = []
        max_angle = self.max_turn_angle_deg + ANGLE_COMPARISON_TOLERANCE_DEG

        for src_idx, edge in enumerate(self._edge_list):
            end = edge[1]
            for following in self.outgoing.get(end, ()):
                if self.rules is not None and self.movement is not None:
                    if not self.rules.allows(edge, following, self.movement):
                        continue
                angle = self.turn_angle(edge, following)
                if angle <= max_angle:
                    weight = self.lengths[following]
                    graph.add_edge(edge, following, length=weight, angle=angle)
                    csr_rows.append(src_idx)
                    csr_cols.append(self._edge_to_idx[following])
                    csr_data.append(weight)
        nx.freeze(graph)

        num_edges = len(self._edge_list)
        csr = csr_matrix(
            (csr_data, (csr_rows, csr_cols)),
            shape=(num_edges, num_edges),
            dtype=np.float64,
        )
        return graph, csr

    def _build_route_tail_cache(
        self,
    ) -> Callable[[DirectedEdgeId, DirectedEdgeId], tuple[DirectedEdge, ...] | None]:
        # Capture only local references (never `self`) so the per-instance LRU cache
        # does not keep this router alive after callers drop it.
        graph = self.graph
        directed_edges = self._directed_edges

        @lru_cache(maxsize=50_000)
        def _route_tail(
            source: DirectedEdgeId, target: DirectedEdgeId
        ) -> tuple[DirectedEdge, ...] | None:
            try:
                route = nx.shortest_path(graph, source, target, weight="length")
            except nx.NetworkXNoPath:
                return None
            return tuple(directed_edges[edge] for edge in route[1:])

        return _route_tail

    # ------------------------------------------------------------------
    # Geometry & turn-angle queries
    # ------------------------------------------------------------------

    def turn_angle(self, incoming_edge: DirectedEdgeId, outgoing_edge: DirectedEdgeId) -> float:
        """Return the local turn angle in degrees between two connected directed edges."""
        return turn_angle_between_tangents(
            self._geoms[incoming_edge].end_tangent,
            self._geoms[outgoing_edge].start_tangent,
        )

    def edge_centroid(self, edges: Iterable[DirectedEdgeId]) -> ProjectedPoint:
        """Return the mean endpoint coordinate of the given directed edges."""
        points = [self._geoms[edge].start for edge in sorted(edges)]
        return ProjectedPoint(
            sum(point.x for point in points) / len(points),
            sum(point.y for point in points) / len(points),
        )

    # ------------------------------------------------------------------
    # Boundary edge orientation helpers
    # ------------------------------------------------------------------

    def directed_stand_edges(self, edges: Iterable[EdgeId]) -> frozenset[DirectedEdgeId]:
        """Expand undirected stand edges into both valid travel directions."""
        return frozenset(
            directed
            for u, v, key in edges
            for directed in ((u, v, key), (v, u, key))
            if directed in self.lengths
        )

    def directed_runway_interface_edges(
        self, node: NodeId, taxiway_edges: Iterable[EdgeId], *, departure: bool
    ) -> list[DirectedEdgeId]:
        """Orient runway-interface taxiway edges into/out of ``node``."""
        result: list[DirectedEdgeId] = []
        for u, v, key in taxiway_edges:
            other = v if u == node else u
            edge: DirectedEdgeId = (other, node, key) if departure else (node, other, key)
            if edge not in self.lengths:
                continue
            if self.rules is not None and canonical_edge_id(edge) in self.rules.crossing_pairs:
                continue
            result.append(edge)
        return result

    # ------------------------------------------------------------------
    # Shortest-path distance & lazy path reconstruction
    # ------------------------------------------------------------------

    def directions(self, edge: EdgeId) -> tuple[DirectedEdgeId, ...]:
        u, v, key = edge
        return tuple(e for e in (edge, (v, u, key)) if e in self.lengths)

    def has_edge(self, edge: DirectedEdgeId) -> bool:
        return edge in self.lengths

    def can_reverse(self, edge: DirectedEdgeId) -> bool:
        """A pushback flip cannot bypass a terminal or runway restriction."""
        u, v, k = edge
        if edge not in self.lengths or (v, u, k) not in self.lengths:
            return False
        if self.rules is None:
            return True
        return (
            self.movement == "departure"
            and self.rules.edges[canonical_edge_id(edge)].effective == "normal"
        )

    def successors(self, edge: DirectedEdgeId) -> tuple[DirectedEdgeId, ...]:
        return tuple(self.graph.successors(edge))

    def edge_index(self, edge: DirectedEdgeId) -> int:
        """Return the compact integer index of ``edge`` in the dual graph."""
        return self._edge_to_idx[edge]

    def distance_array_from_index(self, src_idx: int) -> np.ndarray:
        """Return cached single-source shortest distance array (inf = unreachable)."""
        row = self._dist_rows[src_idx]
        if row is None:
            row = np.asarray(
                csgraph_dijkstra(self._csr, directed=True, indices=src_idx),
                dtype=np.float64,
            )
            self._dist_rows[src_idx] = row
        return row

    def route_tail(
        self, source: DirectedEdgeId, target: DirectedEdgeId
    ) -> tuple[DirectedEdge, ...] | None:
        """Return shortest dual-graph edges excluding ``source`` (lazy path reconstruction)."""
        return self._route_tail(source, target)
