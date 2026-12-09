"""Pydantic request/response schemas for the airport graph editor domain."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from ..shared.identifiers import EdgeIdentity, NodeIdField
from ..shared.schemas import ApiModel, LineStringGeometry, PointGeometry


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


class GraphCommandResponse(ApiModel):
    message: str
    revision: int


class SourceSegmentResponse(ApiModel):
    source_id: str
    source_start_m: float
    source_end_m: float
    reversed: bool


class SourceEdgeProperties(ApiModel):
    source_id: str
    source_type: str
    osm_way_id: str | None = None
    aeroway: str | None = None
    ref: str | None = None
    name: str | None = None
    length_m: float
    derived_edge_count: int = Field(ge=0)


class SourceEdgeFeature(ApiModel):
    type: Literal["Feature"] = "Feature"
    geometry: LineStringGeometry
    properties: SourceEdgeProperties


class SourceEdgeFeatureCollection(ApiModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[SourceEdgeFeature]


class SourceEdgesResponse(ApiModel):
    revision: int
    source_edges: SourceEdgeFeatureCollection


class DeriveSourceSummaryResponse(ApiModel):
    source_id: str
    source_type: str
    osm_way_id: str | None = None
    aeroway: str | None = None
    ref: str | None = None
    name: str | None = None
    length_m: float


class DeriveSnapCandidateResponse(ApiModel):
    osm_node_id: NodeIdField
    id: NodeIdField
    source_index: int
    source_station_m: float
    offset_m: float
    position: tuple[float, float]


class DeriveReusableNodeResponse(ApiModel):
    node_id: NodeIdField
    position: tuple[float, float]
    distance_m: float
    degree: int
    exact_match: bool


class DeriveAttachableEdgeResponse(ApiModel):
    edge: EdgeIdentity
    aeroway: str | None = None
    ref: str | None = None
    distance_m: float
    segment_index: int
    split_station_m: float


class DeriveEndpointPreviewResponse(ApiModel):
    exact_station_m: float
    exact_position: tuple[float, float]
    active_station_m: float
    active_position: tuple[float, float]
    snap_candidates: list[DeriveSnapCandidateResponse]
    selected_snap_osm_node_id: NodeIdField | None = None
    snap_offset_m: float | None = None
    reusable_nodes: list[DeriveReusableNodeResponse]
    selected_reuse_node_id: NodeIdField | None = None
    attachable_edges: list[DeriveAttachableEdgeResponse]
    selected_attach_edge: EdgeIdentity | None = None
    action: Literal["reuse_node", "create_node", "split_edge"]
    planned_node_id: NodeIdField | None = None
    planned_node_source: Literal["existing", "osm", "manual"]
    needs_disambiguation: bool


class DeriveCoverageResponse(ApiModel):
    status: Literal["uncovered", "partial", "covered"]
    all_covered_intervals: list[tuple[float, float]]
    covered_intervals: list[tuple[float, float]]
    missing_intervals: list[tuple[float, float]]
    all_covered_geometries: list[LineStringGeometry]
    covered_geometries: list[LineStringGeometry]
    missing_geometries: list[LineStringGeometry]


class DeriveSourcePreviewResponse(ApiModel):
    revision: int
    source: DeriveSourceSummaryResponse
    start: DeriveEndpointPreviewResponse
    end: DeriveEndpointPreviewResponse
    source_start_m: float
    source_end_m: float
    length_m: float
    reversed: bool
    coverage: DeriveCoverageResponse
    preview_geometry: LineStringGeometry | None = None
    can_submit: bool
    block_reason: str | None = None


class SharpTurnIssueResponse(ApiModel):
    issue_id: str
    node_id: NodeIdField
    position: tuple[float, float]
    edge_a: EdgeIdentity
    edge_b: EdgeIdentity
    turn_angle_deg: float
    min_edge_length_m: float
    involves_parking: bool
    involves_short_edge: bool
    suggested_nodes: list[NodeIdField]


class ComplexJunctionClusterResponse(ApiModel):
    cluster_id: str
    node_ids: list[NodeIdField]
    edge_count: int
    cycle_count: int
    diameter_m: float
    center: tuple[float, float]
    internal_sharp_turn_count: int


class TopologyDiagnosticsResponse(ApiModel):
    revision: int
    max_turn_angle_deg: float
    short_edge_m: float
    sharp_turns: list[SharpTurnIssueResponse]
    complex_junctions: list[ComplexJunctionClusterResponse]


class CollapseNodeInfoResponse(ApiModel):
    node_id: NodeIdField
    position: tuple[float, float]
    degree: int
    manual: bool
    is_runway_interface: bool
    has_parking_edge: bool


class CollapseInternalEdgeResponse(ApiModel):
    edge: EdgeIdentity
    aeroway: str | None = None
    geometry: LineStringGeometry


class CollapseReconnectedEdgeResponse(ApiModel):
    original_edge: EdgeIdentity
    outer_node: NodeIdField
    inner_node: NodeIdField
    aeroway: str | None = None
    strategy: Literal["unchanged", "coincident", "source_extend", "manual_bridge"]
    geometry: LineStringGeometry


class CollapseTurnCheckResponse(ApiModel):
    edge_a: EdgeIdentity
    edge_b: EdgeIdentity
    outer_a: NodeIdField
    outer_b: NodeIdField
    turn_angle_deg: float
    passable: bool


class CollapseNodesPreviewResponse(ApiModel):
    revision: int
    node_ids: list[NodeIdField]
    hub_node_id: NodeIdField | None = None
    hub_position: tuple[float, float]
    is_new_hub: bool
    nodes: list[CollapseNodeInfoResponse]
    removed_node_ids: list[NodeIdField]
    removed_internal_edges: list[CollapseInternalEdgeResponse]
    reconnected_edges: list[CollapseReconnectedEdgeResponse]
    turn_checks: list[CollapseTurnCheckResponse]
    blocked_turn_count: int
    max_turn_angle_deg: float
    warnings: list[str]
    source_records_unchanged: bool


class DeleteEdgePreviewResponse(ApiModel):
    revision: int
    edge: str
    endpoints: list[NodeIdField]
    source_segments: list[SourceSegmentResponse]
    source_preserved: bool


class NodeHalfEdgeResponse(ApiModel):
    half_id: str
    edge: str
    outer_node: NodeIdField
    source_ids: list[str]


class NodePairCandidateResponse(ApiModel):
    pair_id: str
    left: str
    right: str
    endpoints: list[NodeIdField]
    source_ids: list[str]
    same_source: bool
    angle_degrees: float
    geometry: LineStringGeometry
    recommended: bool


class DeleteNodePreviewResponse(ApiModel):
    revision: int
    node: NodeIdField
    degree: int
    half_edges: list[NodeHalfEdgeResponse]
    pair_candidates: list[NodePairCandidateResponse]
    recommended_unpaired: list[str]


class SplitCandidateResponse(ApiModel):
    osm_node_id: NodeIdField
    id: NodeIdField
    source_index: int
    distance_m: float
    offset_m: float
    source_station_m: float
    position: tuple[float, float]


class SplitSourcePreviewResponse(ApiModel):
    revision: int
    source_id: str
    segment_index: int
    source_reversed: bool
    edge: str
    candidates: list[SplitCandidateResponse]
    recommended_node: NodeIdField | None
    manual_position: tuple[float, float]
    manual_station_m: float
