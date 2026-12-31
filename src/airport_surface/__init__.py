"""Build, validate, save, and load airport surface graphs."""

from .aprons import (
    StandApronImportSummary,
    apply_stand_aprons,
    load_stand_aprons_csv,
)
from .geometry import (
    DEFAULT_TANGENT_SAMPLE_M,
    Tangent,
    edge_end_tangents,
    oriented_projected_line,
    turn_angle_between_geometries,
    turn_angle_between_tangents,
)
from .identifiers import EdgeId, EdgeKey, NodeId, OsmId
from .models import (
    AirportGraph,
    GraphMetadata,
    RunwayInterface,
    SourceEdge,
    SourceNode,
    SourceSegment,
    StandCluster,
    canonical_edge_id,
    edge_source_segments,
    mutable_source_attributes,
    parse_runway_refs,
)
from .od_export import AirportOdRecord, OdType, extract_airport_od
from .persistence import DEFAULT_GRAPH_PATH, graph_id, load_graph, save_graph
from .routing_types import (
    DirectedEdge,
    DirectedEdgeId,
    PointLike,
    ProjectedEdges,
    ProjectedPoint,
    RoutingConfig,
    TaxiwayRole,
)
from .source_chain import cumulative_distances, geometry_from_source_segments
from .validation import (
    validate_edge_endpoints,
    validate_edge_sources,
    validate_edges,
    validate_source_intervals,
)

__all__ = [
    "DirectedEdge",
    "DirectedEdgeId",
    "PointLike",
    "ProjectedEdges",
    "ProjectedPoint",
    "RoutingConfig",
    "TaxiwayRole",
    "AirportGraph",
    "AirportOdRecord",
    "DEFAULT_GRAPH_PATH",
    "DEFAULT_TANGENT_SAMPLE_M",
    "GraphMetadata",
    "OdType",
    "RunwayInterface",
    "parse_runway_refs",
    "EdgeId",
    "EdgeKey",
    "NodeId",
    "OsmId",
    "SourceEdge",
    "SourceNode",
    "SourceSegment",
    "StandApronImportSummary",
    "StandCluster",
    "Tangent",
    "apply_stand_aprons",
    "canonical_edge_id",
    "cumulative_distances",
    "edge_end_tangents",
    "edge_source_segments",
    "extract_airport_od",
    "mutable_source_attributes",
    "geometry_from_source_segments",
    "graph_id",
    "load_graph",
    "load_stand_aprons_csv",
    "oriented_projected_line",
    "save_graph",
    "turn_angle_between_geometries",
    "turn_angle_between_tangents",
    "validate_edge_endpoints",
    "validate_edge_sources",
    "validate_edges",
    "validate_source_intervals",
]
