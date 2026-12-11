import networkx as nx
import pytest
from fastapi.testclient import TestClient
from pyproj import Proj

from airport_surface import AirportGraph, load_graph, validate_edge_sources
from airport_workbench.flights.application import create_flight_app
from airport_workbench.graph.application import create_graph_app
from airport_workbench.graph.editor import EditorSession, RevisionConflict


def session():
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(0, 0))
    graph.add_node("2", pos=(0.002, 0))
    return EditorSession(AirportGraph(graph, Proj("EPSG:3857")))


def test_manual_curve_roundtrip_and_complete_undo(tmp_path):
    editor = session()
    editor.draw_connection("1", "2", [(0.001, 0.001)], ref="A", expected_revision=0)
    assert editor.revision == editor.topology_revision == 1
    assert len(editor._history) == 1
    assert editor.graph.number_of_nodes() == 2
    data = next(iter(editor.graph.edges(data=True)))[2]
    coords = list(data["geometry"].coords)
    assert len(coords) == 3
    for got, expected in zip(coords, [(0, 0), (0.001, 0.001), (0.002, 0)]):
        assert got == pytest.approx(expected, abs=1e-12)
    assert data["source_type"] == "manual"
    assert data["aeroway"] == "taxiway"
    validate_edge_sources(editor.airport_graph)
    path = tmp_path / "drawn.json"
    editor.save(path, expected_revision=1)
    restored = load_graph(path)
    validate_edge_sources(restored)
    assert nx.has_path(restored.graph, "1", "2")
    assert next(iter(restored.graph.edges(data=True)))[2]["geometry"].equals(data["geometry"])
    editor.undo(expected_revision=editor.revision)
    assert editor.graph.number_of_edges() == 0
    assert editor.airport_graph.source_edges == {}


@pytest.mark.parametrize("end,points", [("1", []), ("2", [(float("nan"), 0)]), ("2", [(181, 0)])])
def test_invalid_drawing_is_atomic(end, points):
    editor = session()
    with pytest.raises(ValueError):
        editor.draw_connection("1", end, points, expected_revision=0)
    assert editor.revision == 0
    assert not editor.airport_graph.source_edges


def test_revision_conflict():
    editor = session()
    editor.update_node_attributes("1", {"name": "changed"}, expected_revision=0)
    with pytest.raises(RevisionConflict):
        editor.draw_connection("1", "2", [], expected_revision=0)
    assert not editor.airport_graph.source_edges


def test_add_node_and_stub_connection_with_atomic_undo(tmp_path):
    editor = session()
    added = editor.add_node(0.003, 0.001, expected_revision=0)
    assert added.revision == 1
    assert editor.graph.has_node(added.value)
    assert editor.graph.nodes[added.value]["source_type"] == "manual"

    # Draw a stub taxiway edge from existing node "1" to a brand-new free endpoint.
    stub = editor.draw_connection(
        "1",
        None,
        [(0.0005, 0.0005)],
        end_position=(0.001, 0.0015),
        aeroway="taxiway",
        ref="PB1",
        expected_revision=1,
    )
    assert stub.revision == 2
    assert editor.graph.number_of_nodes() == 4
    assert editor.graph.number_of_edges() == 1
    validate_edge_sources(editor.airport_graph)

    # One undo removes both the stub edge and its newly created terminal node.
    editor.undo(expected_revision=2)
    assert editor.graph.number_of_nodes() == 3
    assert editor.graph.number_of_edges() == 0

    # HTTP API supports /api/add-node and /api/draw-connection with end_position.
    app = create_graph_app(editor, tmp_path / "stub.json")
    with TestClient(app) as client:
        res_node = client.post(
            "/api/add-node",
            json={"longitude": 0.004, "latitude": 0.002, "expected_revision": editor.revision},
        )
        assert res_node.status_code == 200
        res_stub = client.post(
            "/api/draw-connection",
            json={
                "start": "1",
                "end": None,
                "end_position": [0.0015, 0.002],
                "intermediate_points": [],
                "aeroway": "taxiway",
                "ref": "PB2",
                "expected_revision": res_node.json()["revision"],
            },
        )
        assert res_stub.status_code == 200
        assert editor.graph.number_of_edges() == 1


def test_api_and_read_only(flight_samples, flight_database_factory):
    payload = {
        "start": "1",
        "end": "2",
        "intermediate_points": [[0.001, 0.001]],
        "expected_revision": 0,
    }
    editor = session()
    with TestClient(create_graph_app(editor)) as client:
        assert client.post("/api/draw-connection", json=payload).status_code == 200
        assert client.post("/api/draw-connection", json=payload).status_code == 409
    read_only = session()
    read_only.draw_connection("1", "2", [], expected_revision=0)
    with TestClient(
        create_flight_app(
            read_only.airport_graph, flight_database=flight_database_factory(flight_samples)
        )
    ) as client:
        assert client.post("/api/draw-connection", json=payload).status_code == 405
