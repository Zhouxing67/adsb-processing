"""Lazy metric geometry for one read-only operation on an airport graph."""

from __future__ import annotations

from shapely.geometry import LineString, Point

from .geometry import XY
from .identifiers import EdgeId, NodeId
from .models import AirportGraph


class ProjectedGeometry:
    """Discard before graph edits. Edge coordinates retain their stored direction."""

    def __init__(self, airport_graph: AirportGraph) -> None:
        self.airport_graph = airport_graph
        self._sources: dict[str, LineString] = {}
        self._edges: dict[EdgeId, LineString] = {}
        self._positions: dict[NodeId, XY] = {}
        self._nodes: dict[NodeId, Point] = {}

    def source(self, source_id: str) -> LineString:
        if source_id not in self._sources:
            source = self.airport_graph.get_source_edge(source_id)
            self._sources[source_id] = self.airport_graph.metric.project_shape(source.geometry)
        return self._sources[source_id]

    def edge(self, edge_id: EdgeId) -> LineString:
        if edge_id not in self._edges:
            geometry = self.airport_graph.graph.edges[edge_id]["geometry"]
            self._edges[edge_id] = self.airport_graph.metric.project_shape(geometry)
        return self._edges[edge_id]

    def node_xy(self, node: NodeId) -> XY:
        if node not in self._positions:
            pos = self.airport_graph.graph.nodes[node]["pos"]
            self._positions[node] = self.airport_graph.metric.project(*pos[:2])
        return self._positions[node]

    def node(self, node: NodeId) -> Point:
        if node not in self._nodes:
            self._nodes[node] = Point(self.node_xy(node))
        return self._nodes[node]
