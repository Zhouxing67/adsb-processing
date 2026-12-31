"""High-precision anomaly detection for looped or illegally reversed taxi routes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph, EdgeId, graph_id
from adsb_processing.path_map import DirectedEdge, find_closed_loop, find_reversal_indices

from .models import AnomalyReasons, AnomalyStatus, RouteEntry

AnomalyCode = Literal["closed_loop", "invalid_reversal"]
DEFAULT_MAX_PUSHBACK_REVERSAL_DISTANCE_M = 300.0


@dataclass(frozen=True, slots=True)
class RouteAnomalyReason:
    """One explainable high-confidence anomaly reason on a taxi route."""

    code: AnomalyCode
    message: str


@dataclass(frozen=True, slots=True)
class RouteAnomalyReport:
    """Anomaly detection verdict for one RouteEntry."""

    route_id: str
    reasons: tuple[RouteAnomalyReason, ...]

    @property
    def status(self) -> AnomalyStatus:
        return AnomalyStatus.ANOMALOUS if self.reasons else AnomalyStatus.PASSED

    def reason_records(self) -> AnomalyReasons:
        return [{"code": reason.code, "message": reason.message} for reason in self.reasons]

    @property
    def is_anomalous(self) -> bool:
        return bool(self.reasons)


def _projected_edge_geometry(
    airport_graph: AirportGraph,
    edge: DirectedEdge,
    cache: dict[EdgeId, LineString | None],
) -> LineString | None:
    edge_id = edge.id
    if edge_id in cache:
        return cache[edge_id]
    edge_data = airport_graph.graph.get_edge_data(edge.from_, edge.to_, edge.key_)
    if not isinstance(edge_data, dict):
        cache[edge_id] = None
        return None
    raw_geometry = edge_data.get("geometry")
    if not isinstance(raw_geometry, LineString):
        cache[edge_id] = None
        return None
    projected = airport_graph.project_shape(raw_geometry)
    cache[edge_id] = projected
    return projected


def _detect_closed_loop(entry: RouteEntry) -> RouteAnomalyReason | None:
    """Flag a true closed cycle after collapsing reverse-same-edge backtracks."""
    loop = find_closed_loop(entry.edges)
    if loop is None:
        return None
    node, cycle_edges = loop
    return RouteAnomalyReason(
        code="closed_loop",
        message=f"存在闭合环路（经 {cycle_edges} 条边后回到节点 {node}）",
    )


def _detect_invalid_reversal(
    entry: RouteEntry,
    *,
    airport_graph: AirportGraph | None,
    projected_cache: dict[EdgeId, LineString | None],
    max_pushback_distance_m: float,
) -> RouteAnomalyReason | None:
    """Flag arrivals with any reversal, multiple reversals, or far-from-stand reversals."""
    reversal_indices = find_reversal_indices(entry.edges)
    if not reversal_indices:
        return None
    pivot_nodes = tuple(entry.edges[index].to_ for index in reversal_indices)
    if entry.movement == "arrival":
        return RouteAnomalyReason(
            code="invalid_reversal",
            message=f"进港路径存在异常折返（拐点节点 {', '.join(pivot_nodes)}）",
        )
    if len(reversal_indices) > 1:
        return RouteAnomalyReason(
            code="invalid_reversal",
            message=(
                f"路径存在 {len(reversal_indices)} 次折返（拐点节点 {', '.join(pivot_nodes)}）"
            ),
        )
    if airport_graph is None or not entry.edges:
        return None
    pivot_edge = entry.edges[reversal_indices[0]]
    start_geom = _projected_edge_geometry(airport_graph, entry.edges[0], projected_cache)
    pivot_geom = _projected_edge_geometry(airport_graph, pivot_edge, projected_cache)
    if start_geom is None or pivot_geom is None:
        return None
    distance_m = float(pivot_geom.distance(start_geom))
    if distance_m > max_pushback_distance_m:
        return RouteAnomalyReason(
            code="invalid_reversal",
            message=(
                f"离港折返远离机位起点（拐点边距起点 {distance_m:.0f}m，"
                f"拐点节点 {pivot_edge.to_}）"
            ),
        )
    return None


def detect_route_anomalies(
    entries: Sequence[RouteEntry],
    *,
    airport_graph: AirportGraph | None = None,
    graph_identity: str | None = None,
    max_pushback_distance_m: float = DEFAULT_MAX_PUSHBACK_REVERSAL_DISTANCE_M,
) -> list[RouteAnomalyReport]:
    """Flag unambiguous closed loops and invalid reversals without false positives on pushbacks."""
    reports: list[RouteAnomalyReport] = []
    seen_ids: set[str] = set()
    expected_graph_id = graph_identity
    if expected_graph_id is None and airport_graph is not None:
        expected_graph_id = graph_id(airport_graph)
    projected_cache: dict[EdgeId, LineString | None] = {}
    for entry in entries:
        if entry.route_id in seen_ids:
            continue
        seen_ids.add(entry.route_id)
        graph_for_entry = (
            airport_graph
            if airport_graph is not None and entry.graph_id == expected_graph_id
            else None
        )
        reasons: list[RouteAnomalyReason] = []
        loop = _detect_closed_loop(entry)
        if loop is not None:
            reasons.append(loop)
        invalid_reversal = _detect_invalid_reversal(
            entry,
            airport_graph=graph_for_entry,
            projected_cache=projected_cache,
            max_pushback_distance_m=max_pushback_distance_m,
        )
        if invalid_reversal is not None:
            reasons.append(invalid_reversal)
        reports.append(RouteAnomalyReport(route_id=entry.route_id, reasons=tuple(reasons)))
    return reports
