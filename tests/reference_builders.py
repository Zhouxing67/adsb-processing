import networkx as nx
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from airport_surface import AirportGraph
from path_map.path import DirectedEdge, Path


def reference_graph():
    projection = Proj("EPSG:32650")
    inverse = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)
    coords = [inverse.transform(450000 + 100 * i, 4428000) for i in range(11)]
    graph = nx.MultiGraph()
    for i, pos in enumerate(
        [inverse.transform(450000, 4430000), coords[0], coords[5], coords[-1]], 1
    ):
        graph.add_node(str(i), pos=pos)
    for a, b, kind, ref in [
        ("1", "2", "runway", "18R/36L"),
        ("2", "3", "taxiway", "T"),
        ("3", "4", "parking_position", "S1"),
    ]:
        graph.add_edge(
            a,
            b,
            aeroway=kind,
            ref=ref,
            geometry=LineString([graph.nodes[a]["pos"], graph.nodes[b]["pos"]]),
        )
    airport = AirportGraph(graph, projection)
    path = Path(airport, [DirectedEdge("2", "3", 0), DirectedEdge("3", "4", 0)])
    return airport, coords, path
