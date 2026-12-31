from pathlib import Path

import networkx as nx
from pyproj import Proj
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from airport_workbench.flights.application import create_flight_app
from airport_workbench.graph.editor import EditorSession
from airport_workbench.shared.surface_state import _edge_colors, build_surface_state


def _browser_state(graph: nx.MultiGraph) -> dict:
    return build_surface_state(AirportGraph(graph, Proj("EPSG:3857")), Path("graph.pkl"))


def test_topology_details_locate_components_parallel_edges_and_isolated_nodes() -> None:
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(0.0, 0.0))
    graph.add_node("2", pos=(1.0, 0.0))
    graph.add_node("3", pos=(5.0, 5.0))
    graph.add_edge("1", "2", key=0, geometry=LineString([(0, 0), (1, 0)]))
    graph.add_edge("1", "2", key=1, geometry=LineString([(0, 0.1), (1, 0.1)]))

    state = _browser_state(graph)
    topology = state["topology"]

    assert [component["size"] for component in topology["components"]] == [2, 1]
    assert topology["component_count"] == 2
    assert topology["largest_component"] == 2
    assert topology["dangling_count"] == 0
    isolated = next(
        feature for feature in state["nodes"]["features"] if feature["properties"]["degree"] == 0
    )
    assert isolated["properties"]["color"] == "#a34f6a"
    assert isolated["properties"]["radius"] == 5
    assert isolated["properties"]["node_type"] == "unclassified"
    assert isolated["properties"]["id"] == "3"
    edge = state["edges"]["features"][0]["properties"]
    assert {edge["u"], edge["v"]} == {"1", "2"}


def test_validation_colors_differ_for_incident_edges() -> None:
    graph = nx.MultiGraph()
    graph.add_edges_from([("1", "2"), ("1", "3"), ("1", "4")])

    colors = _edge_colors(graph)

    assert len(set(colors.values())) == 3


def test_read_only_viewer_hides_editing_state_and_rejects_writes(
    flight_samples, flight_database_factory
) -> None:
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(0.0, 0.0))
    graph.add_node("2", pos=(0.001, 0.0))
    graph.add_edge("1", "2", geometry=LineString([(0.0, 0.0), (0.001, 0.0)]))
    session = EditorSession(AirportGraph(graph, Proj("EPSG:32650")))
    app = create_flight_app(
        session.airport_graph, flight_database=flight_database_factory(flight_samples)
    )
    state_route = next(
        route for route in app.routes if getattr(route, "path", None) == "/api/state"
    )

    assert state_route.endpoint().capabilities.can_edit_graph is False
    assert "/api/update-edge" not in {route.path for route in app.routes if hasattr(route, "path")}
    assert not app.user_middleware
