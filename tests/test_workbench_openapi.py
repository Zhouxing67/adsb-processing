from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import export_workbench_openapi as exporter
from scripts.export_workbench_openapi import (
    export_openapi,
    merge_openapi_documents,
    workbench_openapi_documents,
)


def test_committed_workbench_openapi_contracts_are_current() -> None:
    assert export_openapi(check=True) == []


def test_workbench_modes_export_only_their_available_routes() -> None:
    with patch.object(exporter, "merge_openapi_documents", wraps=merge_openapi_documents) as merge:
        documents = workbench_openapi_documents()
    graph_document, flight_document = merge.call_args.args
    graph_paths = graph_document["paths"]
    flight_paths = flight_document["paths"]
    assert "/api/state" in graph_paths
    assert "/api/state" in flight_paths
    assert "/api/draw-connection" in graph_paths
    assert "/api/draw-connection" not in flight_paths
    assert "/api/flights" in flight_paths
    assert "/api/flights" not in graph_paths
    assert set(documents) == {"workbench.json"}
    document = documents["workbench.json"]
    assert document["info"]["title"] == "Airport Workbench"
    assert "/api/state" in document["paths"]
    assert "/api/draw-connection" in document["paths"]
    assert "/api/flights" in document["paths"]


def test_state_endpoint_has_a_named_response_contract() -> None:
    documents = workbench_openapi_documents()
    for document in documents.values():
        response = document["paths"]["/api/state"]["get"]["responses"]["200"]
        schema = response["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/WorkbenchStateResponse"}


def test_graph_command_endpoints_share_a_named_response_contract() -> None:
    document = workbench_openapi_documents()["workbench.json"]
    command_paths = {
        "/api/draw-connection",
        "/api/derive-source-confirm",
        "/api/collapse-nodes-confirm",
        "/api/delete-edge-confirm",
        "/api/delete-node-confirm",
        "/api/split-source-confirm",
        "/api/update-node",
        "/api/update-edge",
        "/api/stand-clusters/create",
        "/api/stand-clusters/assign",
        "/api/stand-clusters/rename",
        "/api/stand-clusters/delete",
        "/api/save",
        "/api/undo",
        "/api/finish",
    }
    for path in command_paths:
        response = document["paths"][path]["post"]["responses"]["200"]
        schema = response["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/GraphCommandResponse"}


def test_graph_preview_endpoints_have_named_response_contracts() -> None:
    document = workbench_openapi_documents()["workbench.json"]
    endpoints = {
        ("/api/source-edges", "get"): "SourceEdgesResponse",
        ("/api/derive-source-preview", "post"): "DeriveSourcePreviewResponse",
        ("/api/topology-diagnostics", "get"): "TopologyDiagnosticsResponse",
        ("/api/collapse-nodes-preview", "post"): "CollapseNodesPreviewResponse",
        ("/api/delete-edge-preview", "post"): "DeleteEdgePreviewResponse",
        ("/api/delete-node-preview", "post"): "DeleteNodePreviewResponse",
        ("/api/split-source-preview", "post"): "SplitSourcePreviewResponse",
    }
    for (path, method), model in endpoints.items():
        response = document["paths"][path][method]["responses"]["200"]
        schema = response["content"]["application/json"]["schema"]
        assert schema == {"$ref": f"#/components/schemas/{model}"}


def test_flight_endpoints_have_named_response_contracts() -> None:
    document = workbench_openapi_documents()["workbench.json"]
    endpoints = {
        ("/api/flights", "get"): "FlightCatalogueResponse",
        ("/api/flights/{flight_key}", "get"): "FlightDetailResponse",
        ("/api/flight-selection", "get"): "FlightSelectionResponse",
        ("/api/flights/{flight_key}/geometry", "get"): "FlightGeometryResponse",
        ("/api/matches", "post"): "MatchSubmissionResponse",
        ("/api/matches", "get"): "MatchStatusResponse",
        ("/api/routes/coverage", "get"): "RouteCoverageResponse",
        ("/api/routes/detect-anomalies", "post"): "DetectRouteAnomaliesResponse",
        ("/api/routes/batch-review", "post"): "BatchUpdateRouteReviewResponse",
    }
    for (path, method), model in endpoints.items():
        response = document["paths"][path][method]["responses"]["200"]
        schema = response["content"]["application/json"]["schema"]
        assert schema == {"$ref": f"#/components/schemas/{model}"}


@pytest.mark.parametrize("section", ["schemas", "responses", "securitySchemes"])
def test_merge_deduplicates_entries_and_preserves_inputs(section: str) -> None:
    shared = {"description": "shared"}
    a = {
        "info": {"title": "Airport Workbench"},
        "paths": {"/shared": {"get": shared}},
        "components": {section: {"Shared": shared}},
    }
    b = {
        "info": {"title": "Other"},
        "paths": {"/shared": {"get": shared, "post": shared}, "/flight": {"get": shared}},
        "components": {section: {"Shared": shared, "Flight": shared}},
    }
    before = deepcopy((a, b))
    merged = merge_openapi_documents(a, b)
    assert merged["info"] == a["info"]
    assert merged["paths"] == {
        "/shared": {"get": shared, "post": shared}, "/flight": {"get": shared}
    }
    assert merged["components"][section] == {"Shared": shared, "Flight": shared}
    merged["paths"]["/shared"]["get"]["description"] = "changed"
    assert (a, b) == before


@pytest.mark.parametrize("section", ["schemas", "responses", "securitySchemes"])
def test_merge_rejects_conflicting_components(section: str) -> None:
    with pytest.raises(ValueError, match=rf"components\.{section}: Shared"):
        merge_openapi_documents(
            {"components": {section: {"Shared": {"description": "a"}}}},
            {"components": {section: {"Shared": {"description": "b"}}}},
        )


def test_merge_rejects_conflicting_path_methods() -> None:
    with pytest.raises(ValueError, match=r"path /shared: get"):
        merge_openapi_documents(
            {"paths": {"/shared": {"get": {"description": "a"}}}},
            {"paths": {"/shared": {"get": {"description": "b"}}}},
        )


def test_export_removes_legacy_contracts_and_check_is_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(exporter, "OPENAPI_DIRECTORY", tmp_path)
    monkeypatch.setattr(exporter, "workbench_openapi_documents", lambda: {"workbench.json": {}})
    legacy = [tmp_path / name for name in ("graph.json", "flight.json")]
    for path in legacy:
        path.write_text("{}", encoding="utf-8")
    assert export_openapi(check=True) == [tmp_path / "workbench.json", *legacy]
    assert all(path.exists() for path in legacy)
    assert export_openapi() == []
    assert not any(path.exists() for path in legacy)
    assert export_openapi(check=True) == []
