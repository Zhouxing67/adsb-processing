import pytest
from fastapi.testclient import TestClient

from adsb_processing.airport_surface import TaxiwayRole, graph_id, load_graph, save_graph
from airport_workbench.graph.application import create_graph_app
from airport_workbench.graph.editor import EditorSession
from tests.test_operational_routing import airport
from tests.test_source_segments import crossing_graph, pair_id

A = {"u": "2", "v": "5", "key": 0}
B = {"u": "6", "v": "5", "key": 0}
preview = "/api/graph/routing-preview"
apply = "/api/graph/edge-roles"


def test_preview_commit_revision_undo_and_persistence(tmp_path):
    editor = EditorSession(airport())
    original = graph_id(editor.airport_graph)
    body = dict(expected_revision=0, edges=[A, B], role="rapid_exit")
    with TestClient(create_graph_app(editor)) as client:
        result = client.post(preview, json=body).raise_for_status().json()
        marked = [r for r in result["edges"] if r["role"] == "rapid_exit"]
        assert len(marked) == 2 and all(r["departure"] == [] for r in marked)
        assert {tuple(r["arrival"]) for r in marked} == {("2",), ("5",)}
        assert not result["issues"]
        assert original == graph_id(editor.airport_graph) and editor.revision == 0
        assert client.post(apply, json=body).raise_for_status().json()["revision"] == 1
        assert client.post(preview, json=body).status_code == 409
        assert client.post(apply, json=body).status_code == 409
        saved = tmp_path / "roles.json"
        save_graph(editor.airport_graph, saved)
        assert (
            load_graph(saved, verify_hash=True).routing_rules()
            == editor.airport_graph.routing_rules()
        )
        after = client.post(preview, json=dict(expected_revision=1, edges=[], role=None)).json()
        assert after["edges"] == result["edges"]
        client.post("/api/undo", json={"expected_revision": 1}).raise_for_status()
        assert editor.revision == 2 and graph_id(editor.airport_graph) == original


def test_batch_validation_is_atomic_and_single_edit_preserves_metadata():
    editor = EditorSession(airport())
    data = editor.graph.edges["2", "5", 0]
    data["custom"] = "original"
    with TestClient(create_graph_app(editor)) as client:
        for edge in (
            dict(u="7", v="12", key=0),
            dict(u="2", v="3", key=0),
            dict(u="8", v="9", key=0),
        ):
            res = client.post(apply, json=dict(expected_revision=0, edges=[A, edge], role="normal"))
            assert res.status_code in (400, 404)
            assert editor.revision == 0 and "role" not in data
        for rev, patch in enumerate([{"role": "rapid_exit"}, {"name": "Retained"}, {"role": None}]):
            client.post(
                "/api/update-edge",
                json=dict(
                    expected_revision=rev, edge=A, attributes={"aeroway": "taxiway", **patch}
                ),
            ).raise_for_status()
            data = editor.graph.edges["2", "5", 0]
            assert data["custom"] == "original"
            assert data.get("role") == ("rapid_exit" if rev < 2 else None)


def test_merge_and_split_preserve_roles():
    editor = EditorSession(crossing_graph())
    editor.graph.remove_edge("4", "2", 0)
    editor.graph.remove_edge("2", "5", 0)
    editor.set_edge_roles([("1", "2", 0)], TaxiwayRole.EXIT, expected_revision=0)
    plan = editor.node_deletion_plan("2", expected_revision=1).value
    pair = pair_id(plan, {"1", "3"})
    with pytest.raises(ValueError, match="运行用途"):
        editor.remove_node_with_pairs("2", [pair], expected_revision=1)
    editor.set_edge_roles([("2", "3", 0)], TaxiwayRole.EXIT, expected_revision=1)
    editor.remove_node_with_pairs("2", [pair], expected_revision=2)
    key = next(iter(editor.graph.get_edge_data("1", "3")))
    assert editor.graph.edges["1", "3", key]["role"] == "rapid_exit"
    editor.split_source_edge(
        "1",
        "3",
        key,
        *editor.airport_graph.get_source_node("2").position,
        osm_node_id="2",
        expected_revision=3,
    )
    assert [d.get("role") for *_, d in editor.graph.edges(data=True)] == ["rapid_exit"] * 2


def test_rederive_uses_source_interval_and_undo_history():
    session = EditorSession(crossing_graph())
    session.set_edge_roles([("1", "2", 0)], TaxiwayRole.EXIT, expected_revision=0)
    session.remove_derived_edge("1", "2", 0, expected_revision=1)
    preview = session.derive_source_preview("left", expected_revision=2).value
    assert preview["inherited_role"] == "rapid_exit"
    new = session.derive_source_edge("left", expected_revision=2).value
    assert session.graph.edges[new]["role"] == "rapid_exit"
    assert session._previous_role("unknown", 0, 10) == (None, True)
