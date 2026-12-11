"""Shared read-only surface and workbench state contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from .identifiers import EdgeIdentity, NodeIdField
from .schemas import ApiModel, LineStringGeometry, PointGeometry


class NodeProperties(ApiModel):
    id: NodeIdField
    node_type: str
    longitude: float
    latitude: float
    degree: int
    component: int
    topology_role: Literal["isolated", "dangling", "connected"]
    neighbours: str
    editable_attributes: dict[str, JsonValue]
    manual: bool
    color: str
    radius: float


class EdgeProperties(ApiModel):
    id: EdgeIdentity
    u: NodeIdField
    v: NodeIdField
    key: int = Field(ge=0)
    validation_color: str
    geometry_length_m: float
    source_type: str | None = None
    aeroway: str | None = None
    name: str | None = None
    ref: str | None = None
    cluster_id: int | None = None
    editable_attributes: dict[str, JsonValue]


class NodeFeature(ApiModel):
    type: Literal["Feature"] = "Feature"
    geometry: PointGeometry
    properties: NodeProperties


class EdgeFeature(ApiModel):
    type: Literal["Feature"] = "Feature"
    geometry: LineStringGeometry
    properties: EdgeProperties


class NodeFeatureCollection(ApiModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[NodeFeature]


class EdgeFeatureCollection(ApiModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[EdgeFeature]


class TopologyComponent(ApiModel):
    index: int
    size: int
    node_ids: list[NodeIdField]


class ParallelEdgeGroup(ApiModel):
    u: NodeIdField
    v: NodeIdField
    edge_ids: list[EdgeIdentity]


class TopologySummary(ApiModel):
    component_count: int
    largest_component: int
    isolated_count: int
    dangling_count: int
    parallel_pair_count: int
    isolated_nodes: list[NodeIdField]
    dangling_nodes: list[NodeIdField]
    components: list[TopologyComponent]
    parallel_groups: list[ParallelEdgeGroup]


class StandClusterResponse(ApiModel):
    c_id: int = Field(ge=1)
    name: str | None = None
    stands: list[EdgeIdentity]
    stand_refs: list[str]


class WorkbenchCapabilities(ApiModel):
    can_edit_graph: bool
    has_flights: bool
    can_match: bool


class WorkbenchStateResponse(ApiModel):
    graph_id: str | None = None
    nodes: NodeFeatureCollection
    edges: EdgeFeatureCollection
    stand_clusters: list[StandClusterResponse] = Field(default_factory=list)
    node_count: int
    edge_count: int
    flight_count: int
    topology: TopologySummary
    can_undo: bool
    can_finish: bool
    revision: int
    topology_revision: int
    save_path: str
    flight_mode: bool
    capabilities: WorkbenchCapabilities
