"""Local tangent and turn-angle geometry primitives for airport surface graphs."""

from __future__ import annotations

from collections.abc import Iterable
from math import acos, degrees, hypot, isfinite
from typing import TYPE_CHECKING

import numpy as np
from shapely.geometry import LineString, Point

if TYPE_CHECKING:
    from .models import AirportGraph

DEFAULT_TANGENT_SAMPLE_M = 2.0

type Tangent = tuple[float, float]
type XY = tuple[float, float]


def edge_end_tangents(
    projected_line: LineString,
    sample_m: float = DEFAULT_TANGENT_SAMPLE_M,
) -> tuple[Tangent, Tangent]:
    """Return ``(start_tangent, end_tangent)`` along ``projected_line`` coordinate order."""
    if projected_line.length <= 0.0:
        return (0.0, 0.0), (0.0, 0.0)
    distance = min(sample_m, projected_line.length)
    start = Point(projected_line.coords[0])
    end = Point(projected_line.coords[-1])
    start_sample = projected_line.interpolate(distance)
    end_sample = projected_line.interpolate(projected_line.length - distance)
    start_tangent = (start_sample.x - start.x, start_sample.y - start.y)
    end_tangent = (end.x - end_sample.x, end.y - end_sample.y)
    return start_tangent, end_tangent


def turn_angle_between_tangents(incoming: Tangent, outgoing: Tangent) -> float:
    """Return turn angle in degrees (0 = straight ahead, 180 = U-turn)."""
    norm_in = hypot(*incoming)
    norm_out = hypot(*outgoing)
    if norm_in == 0.0 or norm_out == 0.0:
        return 0.0
    cosine = (incoming[0] * outgoing[0] + incoming[1] * outgoing[1]) / (norm_in * norm_out)
    return degrees(acos(max(-1.0, min(1.0, cosine))))


def oriented_projected_line(
    airport_graph: AirportGraph,
    geometry: LineString,
    start_pos: tuple[float, float],
    end_pos: tuple[float, float],
) -> LineString:
    """Return ``geometry`` in projected meters oriented from ``start_pos`` to ``end_pos``."""
    projected = airport_graph.project_shape(geometry)
    start_pt = Point(airport_graph.project.transform(*start_pos[:2]))
    end_pt = Point(airport_graph.project.transform(*end_pos[:2]))
    first_pt = Point(projected.coords[0])
    last_pt = Point(projected.coords[-1])
    forward = first_pt.distance(start_pt) + last_pt.distance(end_pt)
    reverse = first_pt.distance(end_pt) + last_pt.distance(start_pt)
    if reverse < forward:
        return LineString(list(projected.coords)[::-1])
    return projected


def turn_angle_between_geometries(
    airport_graph: AirportGraph,
    node_pos: tuple[float, float],
    geom_a: LineString,
    outer_a_pos: tuple[float, float],
    geom_b: LineString,
    outer_b_pos: tuple[float, float],
    *,
    sample_m: float = DEFAULT_TANGENT_SAMPLE_M,
) -> float:
    """Compute local turn angle (deg) traversing ``outer_a -> node -> outer_b``."""
    line_a = oriented_projected_line(airport_graph, geom_a, outer_a_pos, node_pos)
    line_b = oriented_projected_line(airport_graph, geom_b, node_pos, outer_b_pos)
    _, incoming = edge_end_tangents(line_a, sample_m)
    outgoing, _ = edge_end_tangents(line_b, sample_m)
    return turn_angle_between_tangents(incoming, outgoing)


def stand_anchors(graph: AirportGraph, *, geographic: bool = False) -> dict[str, XY]:
    """Use only stands with a single unambiguous dead end in the graph."""
    anchors: dict[str, XY] = {}
    for ref, edges in graph.stand_to_edges.items():
        ends = {n for edge in edges for n in edge[:2] if graph.graph.degree(n) == 1}
        if len(ends) != 1:
            continue
        pos = graph.graph.nodes[ends.pop()].get("pos")
        if pos is not None:
            xy = (pos[0], pos[1]) if geographic else graph.project.transform(*pos[:2])
            if all(map(isfinite, xy)):
                anchors[ref] = xy
    return anchors


def project_lonlat(
    graph: AirportGraph,
    longitudes: Iterable[float],
    latitudes: Iterable[float],
) -> list[XY]:
    """Project equal-length WGS84 longitude/latitude sequences into metric coordinates once."""
    lons = np.fromiter(longitudes, dtype=np.float64)
    lats = np.fromiter(latitudes, dtype=np.float64)
    if lons.size != lats.size:
        raise ValueError("longitudes and latitudes must have equal length")
    if lons.size == 0:
        return []
    xs, ys = graph.project.transform(lons, lats)
    return list(zip(xs.tolist(), ys.tolist()))
