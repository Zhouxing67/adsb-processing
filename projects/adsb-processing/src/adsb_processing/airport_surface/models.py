"""Project-owned airport surface graph and immutable OSM source records."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Self

import networkx as nx
from pyproj import Proj, Transformer
from shapely.geometry import LineString, Point
from shapely.geometry.base import BaseGeometry

from adsb_processing.airport_surface.runway.direction import (
    Directions,
    build_runway_axes,
    interface_directions,
)
from adsb_processing.utils.projection import MetricProjection
from adsb_processing.utils.runway import parse_runway_refs as parse_runway_refs

from .geometry import (
    DEFAULT_TANGENT_SAMPLE_M,
    edge_end_tangents,
    turn_angle_between_tangents,
)
from .identifiers import (
    EdgeId,
    EdgeKey,
    NodeId,
    OsmId,
    normalize_osm_id,
    validate_edge_key,
    validate_node_id,
)
from .routing_types import Movement, ProjectedEdges, RoutingConfig, TaxiwayRole

if TYPE_CHECKING:
    from .routing import RoutingGraph
    from .routing_builder import RoutingGraphBuilder
    from .routing_rules import RoutingRules


def _freeze_source_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType(
            {deepcopy(key): _freeze_source_value(item) for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_source_value(item) for item in value)
    return deepcopy(value)


def mutable_source_attributes(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """Return a detached mutable copy of recursively frozen source attributes."""

    def thaw(value: Any) -> Any:
        if isinstance(value, Mapping):
            return {deepcopy(key): thaw(item) for key, item in value.items()}
        if isinstance(value, tuple):
            return [thaw(item) for item in value]
        return deepcopy(value)

    return {key: thaw(value) for key, value in attributes.items()}


@dataclass(frozen=True, slots=True)
class SourceNode:
    """One canonical OSM node and any exactly colocated OSM aliases."""

    node_id: NodeId
    position: tuple[float, float]
    osm_node_ids: tuple[NodeId, ...]
    attributes: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "node_id", validate_node_id(self.node_id))
        object.__setattr__(self, "position", tuple(self.position[:2]))
        object.__setattr__(
            self,
            "osm_node_ids",
            tuple(normalize_osm_id(node_id) for node_id in self.osm_node_ids),
        )
        object.__setattr__(
            self,
            "attributes",
            _freeze_source_value(normalize_surface_attributes(self.attributes)),
        )


@dataclass(frozen=True, slots=True)
class SourceEdge:
    """An immutable complete OSM way or explicitly created manual source."""

    source_id: str
    geometry: LineString
    source_type: str
    osm_way_id: OsmId | None = None
    osm_node_ids: tuple[NodeId, ...] = ()
    attributes: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.osm_way_id is not None:
            object.__setattr__(self, "osm_way_id", normalize_osm_id(self.osm_way_id))
        object.__setattr__(
            self,
            "osm_node_ids",
            tuple(normalize_osm_id(node_id) for node_id in self.osm_node_ids),
        )
        object.__setattr__(
            self,
            "attributes",
            _freeze_source_value(normalize_surface_attributes(self.attributes, edge=True)),
        )


@dataclass(frozen=True, slots=True)
class SourceSegment:
    """One ordered interval of an immutable SourceEdge used by a graph edge."""

    source_id: str
    source_start_m: float
    source_end_m: float
    reversed: bool = False

    def __post_init__(self) -> None:
        start = float(self.source_start_m)
        end = float(self.source_end_m)
        if start < 0 or end <= start:
            raise ValueError(f"Invalid source interval: {(start, end)!r}")
        object.__setattr__(self, "source_start_m", start)
        object.__setattr__(self, "source_end_m", end)


def edge_source_segments(data: Mapping[str, Any]) -> tuple[SourceSegment, ...]:
    """Read the authoritative source chain stored on a schema-v2 edge."""
    raw_segments = data.get("source_segments")
    if raw_segments is None:
        return ()
    return tuple(
        item
        if isinstance(item, SourceSegment)
        else SourceSegment(
            item["source_id"],
            item["source_start_m"],
            item["source_end_m"],
            item.get("reversed", False),
        )
        for item in raw_segments
    )


@dataclass(frozen=True, slots=True)
class GraphMetadata:
    airport: str
    build_issues: tuple[str, ...] = ()

    @classmethod
    def unknown_airport(cls) -> Self:
        return cls(airport="UNKNOWN")


def canonical_edge_id(edge: EdgeId) -> EdgeId:
    """Return an orientation-independent canonical EdgeId for undirected lookups."""
    u, v, key = edge
    node_u = validate_node_id(u)
    node_v = validate_node_id(v)
    edge_key = validate_edge_key(key)
    return (node_u, node_v, edge_key) if node_u <= node_v else (node_v, node_u, edge_key)


@dataclass(frozen=True, slots=True)
class StandCluster:
    """One manually grouped cluster of parking_position edges."""

    c_id: int
    stands: tuple[EdgeId, ...] = ()
    name: str | None = None

    def __post_init__(self) -> None:
        cluster_id = int(self.c_id)
        if cluster_id < 1:
            raise ValueError(f"StandCluster c_id must be >= 1, got {self.c_id!r}")
        object.__setattr__(self, "c_id", cluster_id)
        deduped: list[EdgeId] = []
        seen: set[EdgeId] = set()
        for raw_edge in self.stands:
            u, v, key = raw_edge
            edge: EdgeId = (validate_node_id(u), validate_node_id(v), validate_edge_key(key))
            canon = canonical_edge_id(edge)
            if canon in seen:
                continue
            seen.add(canon)
            deduped.append(edge)
        object.__setattr__(self, "stands", tuple(deduped))
        cleaned_name = str(self.name).strip() if self.name is not None else None
        object.__setattr__(self, "name", cleaned_name or None)


SURFACE_EDGE_AEROWAYS = frozenset({"taxiway", "runway", "parking_position"})


def normalize_surface_attributes(attrs: Mapping[str, Any], *, edge: bool = False) -> dict[str, Any]:
    """Normalize known graph tags while preserving arbitrary source metadata."""
    result = dict(attrs)
    for key in ("aeroway", "ref", "name"):
        value = attrs.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(f"{key} 必须为字符串或空值")
        value = value.strip()
        if key == "ref":
            value = value.upper()
        elif key == "aeroway":
            value = value.lower()
            if edge and value and value not in SURFACE_EDGE_AEROWAYS:
                raise ValueError(f"不支持的 aeroway 类型：{value}")
        result[key] = value or None
    if edge and "role" in result:
        role = result.pop("role")
        if role is not None:
            if result.get("aeroway") != "taxiway":
                raise ValueError("role 仅适用于滑行道")
            result["role"] = TaxiwayRole(role).value
    return result


@dataclass(frozen=True, slots=True)
class RunwayInterface:
    node: NodeId
    runway_refs: frozenset[str]
    taxiway_edges: tuple[EdgeId, ...]
    runway_edges: tuple[EdgeId, ...] = ()
    directions: Mapping[EdgeId, Directions] = field(default_factory=dict, hash=False)

    def direction(self, edge: EdgeId, *, is_departure: bool) -> str | None:
        pair = self.directions.get(canonical_edge_id(edge))
        return pair[1 if is_departure else 0] if pair else None


class AirportGraph:
    """Airport topology, projection helpers, and authoritative source registries."""

    wgs84 = MetricProjection.wgs84

    def __init__(
        self,
        graph: nx.MultiGraph,
        projection: Proj | MetricProjection,
        *,
        source_nodes: Mapping[NodeId, SourceNode] | None = None,
        source_edges: Mapping[str, SourceEdge] | None = None,
        node_aliases: Mapping[NodeId, NodeId] | None = None,
        metadata: GraphMetadata | None = None,
        stand_clusters: Sequence[StandCluster] | Mapping[int, StandCluster] | None = None,
    ) -> None:
        self.graph = graph
        for node in self.graph:
            validate_node_id(node)
        for _u, _v, key in self.graph.edges(keys=True):
            validate_edge_key(key)
        self.metric = (
            projection if isinstance(projection, MetricProjection) else MetricProjection(projection)
        )
        self.source_nodes = dict(source_nodes or {})
        self.source_edges = dict(source_edges or {})
        self.node_aliases = dict(node_aliases or {})
        self.metadata = GraphMetadata.unknown_airport() if metadata is None else metadata
        if stand_clusters is None:
            self.stand_clusters: dict[int, StandCluster] = {}
        elif isinstance(stand_clusters, Mapping):
            self.stand_clusters = {int(c_id): cluster for c_id, cluster in stand_clusters.items()}
        else:
            self.stand_clusters = {cluster.c_id: cluster for cluster in stand_clusters}
        for _, data in self.graph.nodes(data=True):
            data.update(normalize_surface_attributes(data))
        for _, _, data in self.graph.edges(data=True):
            data.update(normalize_surface_attributes(data, edge=True))
            if data.get("role") is None:
                data.pop("role", None)
            segments = edge_source_segments(data)
            if segments:
                data["source_segments"] = segments
        self.rebuild_stand_index()
        self.rebuild_cluster_index()
        self.rebuild_runway_interfaces()

    @property
    def projection(self) -> Proj:
        return self.metric.projection

    @property
    def project(self) -> Transformer:
        return self.metric.forward

    @property
    def to_wgs84(self) -> Transformer:
        return self.metric.inverse

    def projected_edges(self) -> ProjectedEdges:
        """Stable order breaks ties in both candidate recall and shortest paths."""
        result: list[tuple[EdgeId, LineString]] = []
        for u, v, key in sorted(map(canonical_edge_id, self.graph.edges(keys=True))):
            if u == v:
                continue
            line = self.project_shape(self.oriented_edge_geometry(u, v, key))
            if not line.is_empty and line.length > 1e-9:
                result.append(((u, v, key), line))
        return tuple(result)

    def routing_snapshot(self) -> RoutingGraphBuilder:
        """Share one projection and compiler across both routers and spatial recall."""
        from .routing_builder import RoutingGraphBuilder

        if self._routing_builder is None:
            self._routing_builder = RoutingGraphBuilder(self)
        return self._routing_builder

    def routing_rules(self) -> RoutingRules:
        """Read both direction sets and diagnostics without allocating shortest-path graphs."""
        return self.routing_snapshot().rules

    def routing_graph(
        self,
        movement: Movement | RoutingConfig | None = None,
        config: RoutingConfig = RoutingConfig(),
        *,
        projected: ProjectedEdges | None = None,
        preview: bool = False,
    ) -> RoutingGraph:
        """Omitting movement retains the legacy bidirectional matching contract."""
        from .routing import RoutingGraph

        if isinstance(movement, RoutingConfig):
            config, movement = movement, None
        if movement is None:
            return RoutingGraph(self.projected_edges() if projected is None else projected, config)
        if projected is not None:
            raise ValueError("Operational routing owns its projected snapshot")
        return self.routing_snapshot().build(movement, config, preview=preview)

    def __getstate__(self) -> dict[str, Any]:
        # Do not transport per-process shortest-path caches to workers.
        return {**vars(self), "_routing_builder": None}

    def copy(self) -> AirportGraph:
        return AirportGraph(
            deepcopy(self.graph),
            self.projection,
            source_nodes=self.source_nodes,
            source_edges=self.source_edges,
            node_aliases=self.node_aliases,
            metadata=self.metadata,
            stand_clusters=dict(self.stand_clusters),
        )

    # ------------------------------------------------------------------
    # Stand index & lookups
    # ------------------------------------------------------------------

    def rebuild_stand_index(self) -> None:
        """Map OSM stand refs to canonical edge IDs and back; unlabelled stands are omitted.

        The forward index groups every labelled edge by ref.
        Direct graph mutations require an explicit rebuild.
        """
        self._routing_builder: RoutingGraphBuilder | None = None
        forward: dict[str, list[EdgeId]] = {}
        reverse: dict[EdgeId, str] = {}
        for u, v, key, data in self.graph.edges(keys=True, data=True):
            if data.get("aeroway") != "parking_position":
                continue
            ref = data.get("ref")
            if ref is None or not str(ref).strip():
                continue
            stand_id = str(ref).strip().upper()
            edge_id = canonical_edge_id((u, v, key))
            forward.setdefault(stand_id, []).append(edge_id)
            reverse[edge_id] = stand_id
        self.stand_to_edges = {stand_id: tuple(edges) for stand_id, edges in forward.items()}
        self.edge_to_stand = reverse

    def stand_for_edge(self, edge: EdgeId) -> str | None:
        """Return the stand ref for an undirected edge, regardless of orientation."""
        return self.edge_to_stand.get(canonical_edge_id(edge))

    # ------------------------------------------------------------------
    # Stand cluster index & management
    # ------------------------------------------------------------------

    def rebuild_cluster_index(self) -> None:
        """Build O(1) lookup indices from stand edges and stand refs to StandCluster."""
        edge_to_cluster: dict[EdgeId, int] = {}
        stand_ref_to_cluster: dict[str, int] = {}
        cluster_to_refs: dict[int, list[str]] = {}
        for c_id, cluster in sorted(self.stand_clusters.items()):
            refs: list[str] = []
            seen_refs: set[str] = set()
            for edge in cluster.stands:
                canon = canonical_edge_id(edge)
                edge_to_cluster[canon] = c_id
                stand_ref = self.stand_for_edge(edge)
                if stand_ref is not None and stand_ref not in seen_refs:
                    seen_refs.add(stand_ref)
                    refs.append(stand_ref)
                    stand_ref_to_cluster[stand_ref] = c_id
            cluster_to_refs[c_id] = refs
        self.edge_to_cluster: dict[EdgeId, int] = edge_to_cluster
        self.stand_ref_to_cluster: dict[str, int] = stand_ref_to_cluster
        self.cluster_to_stand_refs: dict[int, tuple[str, ...]] = {
            c_id: tuple(refs) for c_id, refs in cluster_to_refs.items()
        }

    def cluster_for_edge(self, edge: EdgeId) -> StandCluster | None:
        """Return the StandCluster containing ``edge``, regardless of orientation."""
        c_id = self.edge_to_cluster.get(canonical_edge_id(edge))
        return self.stand_clusters.get(c_id) if c_id is not None else None

    def cluster_for_stand(self, stand_ref: str) -> StandCluster | None:
        """Return the StandCluster containing ``stand_ref``, if assigned."""
        c_id = self.stand_ref_to_cluster.get(stand_ref.strip().upper())
        return self.stand_clusters.get(c_id) if c_id is not None else None

    def stand_refs_in_cluster(self, c_id: int) -> tuple[str, ...]:
        """Return all stand refs belonging to cluster ``c_id``."""
        return self.cluster_to_stand_refs.get(c_id, ())

    def stand_apron_map(self) -> dict[str, str]:
        """Return ``stand_ref -> apron_name`` derived from named StandClusters."""
        mapping: dict[str, str] = {}
        for stand_ref, c_id in sorted(self.stand_ref_to_cluster.items()):
            cluster = self.stand_clusters.get(c_id)
            if cluster is not None and cluster.name:
                mapping[stand_ref] = cluster.name
        return mapping

    def next_cluster_id(self) -> int:
        """Return the next unused positive integer cluster id."""
        return max(self.stand_clusters, default=0) + 1

    def prune_empty_clusters(self) -> int:
        """Remove any StandCluster with no assigned stand edges and rebuild indices."""
        empty_ids = [c_id for c_id, cluster in self.stand_clusters.items() if not cluster.stands]
        if not empty_ids:
            return 0
        for c_id in empty_ids:
            del self.stand_clusters[c_id]
        self.rebuild_cluster_index()
        return len(empty_ids)

    # ------------------------------------------------------------------
    # Runway interface index & lookups
    # ------------------------------------------------------------------

    def rebuild_runway_interfaces(self) -> None:
        """Index runway-taxiway interface nodes and symmetric runway boundary edges.

        - ``_interfaces_by_node`` maps each node incident to both runway and taxiway
          edges to a ``RunwayInterface`` (queried via ``runway_interface_at`` and
          ``iter_runway_interfaces``).
        - ``runway_to_edges`` maps each uppercase runway designator (e.g. ``"01"``)
          to the incident taxiway boundary edges (symmetric with ``stand_to_edges``).
        """
        self._routing_builder = None
        self._runway_refs: dict[EdgeId, tuple[str, ...]] = {}
        incident: dict[NodeId, dict[str, list[EdgeId]]] = {}
        for u, v, key, data in self.graph.edges(keys=True, data=True):
            kind = data.get("aeroway")
            if kind in ("runway", "taxiway"):
                edge_id = canonical_edge_id((u, v, key))
                if kind == "runway":
                    self._runway_refs[edge_id] = parse_runway_refs(data.get("ref"))
                for node in {u, v}:
                    incident.setdefault(node, {"runway": [], "taxiway": []})[kind].append(edge_id)
        forward: dict[str, list[EdgeId]] = {}
        axes = build_runway_axes(self)
        self._interfaces_by_node: dict[NodeId, RunwayInterface] = {}
        for node, kinds in incident.items():
            if not (kinds["runway"] and kinds["taxiway"]):
                continue
            runway_edges = tuple(kinds["runway"])
            taxiway_edges = tuple(kinds["taxiway"])
            refs = frozenset(ref for edge in runway_edges for ref in self._runway_refs[edge])
            directions: dict[EdgeId, Directions] = {}
            if all(frozenset(self._runway_refs[e]) == refs for e in runway_edges):
                if len(refs) == 1:
                    ref = next(iter(refs))
                    directions = {edge: (ref, ref) for edge in taxiway_edges}
                elif axis := axes.get(refs):
                    directions = {
                        edge: interface_directions(self, node, edge, axis) for edge in taxiway_edges
                    }
            self._interfaces_by_node[node] = RunwayInterface(
                node, refs, taxiway_edges, runway_edges, MappingProxyType(directions)
            )
            for taxiway_edge in taxiway_edges:
                for ref in refs:
                    forward.setdefault(ref, []).append(taxiway_edge)
        self.runway_to_edges: dict[str, tuple[EdgeId, ...]] = {
            ref: tuple(dict.fromkeys(edges)) for ref, edges in forward.items()
        }

    def runway_edges(self, runway_ref: str | None = None) -> Iterator[EdgeId]:
        """Yield undirected runway surface edges, including unlabelled ones when unfiltered."""
        ref = runway_ref.strip().upper() if runway_ref is not None else None
        return (edge for edge, refs in self._runway_refs.items() if ref is None or ref in refs)

    def runway_edge_refs(self, edge: EdgeId) -> tuple[str, ...]:
        """Return designators in source order for a runway surface edge."""
        return self._runway_refs.get(canonical_edge_id(edge), ())

    def iter_runway_interfaces(self, runway_ref: str | None = None) -> Iterator[RunwayInterface]:
        """Yield junctions incident to a runway with the requested designator."""
        ref = runway_ref.strip().upper() if runway_ref is not None else None
        return (
            item
            for item in self._interfaces_by_node.values()
            if ref is None or ref in item.runway_refs
        )

    def is_runway_crossing(self, edge: EdgeId) -> bool:
        return self.graph.edges[edge].get("role") == TaxiwayRole.CROSSING

    def runway_interface_at(self, node: NodeId) -> RunwayInterface | None:
        """Look up one junction without enumerating the airport's interfaces."""
        return self._interfaces_by_node.get(node)

    # ------------------------------------------------------------------
    # Geometry projection & source provenance
    # ------------------------------------------------------------------

    def project_shape[T: BaseGeometry](self, geometry: T) -> T:
        """Transform coordinates while preserving the input geometry kind."""
        return self.metric.project_shape(geometry)

    def to_wgs84_shape[T: BaseGeometry](self, geometry: T) -> T:
        """Transform coordinates while preserving the input geometry kind."""
        return self.metric.unproject_shape(geometry)

    def length(self, geometry: BaseGeometry) -> float:
        return self.project_shape(geometry).length

    def oriented_edge_geometry(self, u: NodeId, v: NodeId, key: EdgeKey) -> LineString:
        """Return edge geometry oriented along ``u -> v`` in WGS84 coordinates."""
        data = self.graph.edges[u, v, key]
        geometry = data["geometry"]
        if not isinstance(geometry, LineString):
            raise ValueError(f"Edge {(u, v, key)} geometry must be a LineString")
        node_position = self.graph.nodes[u].get("pos")
        if node_position is None:
            forward = data.get("first") == u if "first" in data else True
        else:
            forward = geometry.coords[0][:2] == tuple(node_position)[:2]
            if not forward:
                # OSM coordinates can differ by tiny floating point noise.
                node_point = Point(node_position)
                forward = Point(geometry.coords[0]).distance(node_point) <= Point(
                    geometry.coords[-1]
                ).distance(node_point)
        return geometry if forward else LineString(reversed(geometry.coords))

    def turn_angle(
        self,
        edge_a: EdgeId,
        edge_b: EdgeId,
        via_node: NodeId,
        *,
        sample_m: float = DEFAULT_TANGENT_SAMPLE_M,
    ) -> float:
        """Return the local turn angle (deg) traversing ``edge_a -> via_node -> edge_b``."""
        ua, va, ka = edge_a
        ub, vb, kb = edge_b
        if via_node == va:
            outer_a = ua
        elif via_node == ua:
            outer_a = va
        else:
            raise ValueError(f"Edge {edge_a!r} is not incident to node {via_node!r}")
        if via_node == ub:
            outer_b = vb
        elif via_node == vb:
            outer_b = ub
        else:
            raise ValueError(f"Edge {edge_b!r} is not incident to node {via_node!r}")

        line_a = self.project_shape(self.oriented_edge_geometry(outer_a, via_node, ka))
        line_b = self.project_shape(self.oriented_edge_geometry(via_node, outer_b, kb))
        _, incoming = edge_end_tangents(line_a, sample_m)
        outgoing, _ = edge_end_tangents(line_b, sample_m)
        return turn_angle_between_tangents(incoming, outgoing)

    def canonical_node_id(self, node_id: NodeId) -> NodeId:
        return self.node_aliases.get(node_id, node_id)

    def get_source_node(self, node_id: NodeId) -> SourceNode:
        return self.source_nodes[self.canonical_node_id(node_id)]

    def get_source_edge(self, source_id: str) -> SourceEdge:
        return self.source_edges[source_id]
