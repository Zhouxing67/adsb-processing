"""HTTP routes for interactive airport graph editing."""

from __future__ import annotations

from pathlib import Path as FilePath
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StrictInt, field_validator

from adsb_processing.airport_surface import EdgeId, TaxiwayRole
from adsb_processing.airport_surface.models import normalize_surface_attributes
from adsb_processing.utils.json_value import to_json_value

from ..shared.identifiers import EdgeIdentity, NodeIdField
from ..shared.schemas import (
    normalize_optional_code,
    normalize_optional_text,
)
from .editor import EditorSession
from .schemas import (
    CollapseNodesPreviewResponse,
    DeleteEdgePreviewResponse,
    DeleteNodePreviewResponse,
    DeriveSourcePreviewResponse,
    GraphCommandResponse,
    SourceEdgesResponse,
    SplitSourcePreviewResponse,
    TopologyDiagnosticsResponse,
)


class VersionedRequest(BaseModel):
    expected_revision: StrictInt


class AddNodeRequest(VersionedRequest):
    longitude: float
    latitude: float


class DrawConnectionRequest(VersionedRequest):
    start: NodeIdField
    end: NodeIdField | None = None
    end_position: tuple[float, float] | None = None
    intermediate_points: list[tuple[float, float]] = Field(default_factory=list, max_length=10000)
    aeroway: str = "taxiway"
    ref: str | None = None

    @field_validator("aeroway")
    @classmethod
    def _clean_aeroway(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("ref")
    @classmethod
    def _clean_ref(cls, value: str | None) -> str | None:
        return normalize_optional_code(value)


class DeriveEndpointSpecRequest(BaseModel):
    station_m: float | None = None
    longitude: float | None = None
    latitude: float | None = None
    snap_osm_node_id: NodeIdField | None = None
    reuse_node_id: NodeIdField | None = None
    attach_edge: EdgeIdentity | None = None
    create_new_node: bool = False

    def to_session_dict(self) -> dict[str, Any]:
        return {
            "station_m": self.station_m,
            "longitude": self.longitude,
            "latitude": self.latitude,
            "snap_osm_node_id": self.snap_osm_node_id,
            "reuse_node_id": self.reuse_node_id,
            "attach_edge": self.attach_edge.as_tuple() if self.attach_edge is not None else None,
            "create_new_node": self.create_new_node,
        }


class DeriveSourceRequest(VersionedRequest):
    source_id: str
    start: DeriveEndpointSpecRequest | None = None
    end: DeriveEndpointSpecRequest | None = None


class CollapseNodesRequest(VersionedRequest):
    node_ids: list[NodeIdField] = Field(default_factory=list)
    hub_node_id: NodeIdField | None = None
    hub_position: tuple[float, float] | None = None
    max_turn_angle_deg: float = Field(default=130.0, gt=0.0, le=180.0)


class UpdatedNodeAttributes(VersionedRequest):
    node: NodeIdField
    attributes: dict[str, Any]

    @field_validator("attributes")
    @classmethod
    def _clean_attributes(cls, value: dict[str, Any]) -> dict[str, Any]:
        return normalize_surface_attributes(value)


class UpdatedEdgeAttributes(VersionedRequest):
    edge: EdgeIdentity
    attributes: dict[str, Any]

    @field_validator("attributes")
    @classmethod
    def _clean_attributes(cls, value: dict[str, Any]) -> dict[str, Any]:
        result = normalize_surface_attributes(value, edge=True)
        if "role" in value and value["role"] is None:
            result["role"] = None
        return result


class EdgeRolesRequest(VersionedRequest):
    edges: list[EdgeIdentity] = Field(min_length=1)
    role: TaxiwayRole | None


class RoutingPreviewRequest(VersionedRequest):
    edges: list[EdgeIdentity]
    role: TaxiwayRole | None


class PreviewEdge(BaseModel):
    edge: EdgeIdentity
    role: TaxiwayRole | None
    effective: str
    source: str
    root: str | None
    arrival: list[str]
    departure: list[str]
    conflict: str | None


class PreviewIssue(BaseModel):
    code: str
    edges: list[EdgeIdentity]
    blocking: bool


class RoutingPreview(BaseModel):
    revision: int
    edges: list[PreviewEdge]
    issues: list[PreviewIssue]


def _identity(edge: EdgeId) -> EdgeIdentity:
    return EdgeIdentity(u=edge[0], v=edge[1], key=edge[2])


class EdgeRequest(VersionedRequest):
    edge: EdgeIdentity


class NodeDeletionRequest(VersionedRequest):
    node: NodeIdField
    pair_ids: list[str] = Field(default_factory=list)
    discard_unpaired: bool = False


class SourceSplitRequest(VersionedRequest):
    edge: EdgeIdentity
    longitude: float
    latitude: float
    osm_node_id: NodeIdField | None = None


class CreateStandClusterRequest(VersionedRequest):
    edges: list[EdgeIdentity] = Field(min_length=1)
    name: str | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        return normalize_optional_text(value)


class AssignStandClusterRequest(VersionedRequest):
    edges: list[EdgeIdentity] = Field(min_length=1)
    c_id: StrictInt | None = None


class RenameStandClusterRequest(VersionedRequest):
    c_id: StrictInt
    name: str | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        return normalize_optional_text(value)


class DeleteStandClusterRequest(VersionedRequest):
    c_id: StrictInt


def build_graph_router(
    session: EditorSession,
    save_path: FilePath,
    on_finish: Callable[[], None] | None,
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/add-node")
    def add_node(item: AddNodeRequest) -> GraphCommandResponse:
        try:
            result = session.add_node(
                item.longitude,
                item.latitude,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return GraphCommandResponse(
            message=f"已添加节点 {result.value}，可撤销；点击保存持久化",
            revision=result.revision,
        )

    @router.post("/api/draw-connection")
    def draw_connection(item: DrawConnectionRequest) -> GraphCommandResponse:
        try:
            result = session.draw_connection(
                item.start,
                item.end,
                item.intermediate_points,
                end_position=item.end_position,
                aeroway=item.aeroway,
                ref=item.ref,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return GraphCommandResponse(
            message="已添加人工连接，可撤销；点击保存持久化",
            revision=result.revision,
        )

    def _serialize_derive_endpoint(endpoint: dict[str, Any]) -> dict[str, Any]:
        payload = {
            name: to_json_value(value)
            for name, value in endpoint.items()
            if not name.startswith("_") and name not in {"attachable_edges", "selected_attach_edge"}
        }
        payload["attachable_edges"] = [
            {
                **{k: to_json_value(v) for k, v in item.items() if k != "edge"},
                "edge": {"u": item["edge"][0], "v": item["edge"][1], "key": item["edge"][2]},
            }
            for item in endpoint["attachable_edges"]
        ]
        selected_attach = endpoint["selected_attach_edge"]
        payload["selected_attach_edge"] = (
            {"u": selected_attach[0], "v": selected_attach[1], "key": selected_attach[2]}
            if selected_attach is not None
            else None
        )
        return payload

    @router.get("/api/source-edges")
    def source_edges() -> SourceEdgesResponse:
        with session.lock:
            return SourceEdgesResponse.model_validate(
                {
                    "revision": session.revision,
                    "source_edges": to_json_value(session.source_edges_feature_collection()),
                }
            )

    @router.post("/api/derive-source-preview")
    def derive_source_preview(item: DeriveSourceRequest) -> DeriveSourcePreviewResponse:
        try:
            result = session.derive_source_preview(
                item.source_id,
                item.start.to_session_dict() if item.start is not None else None,
                item.end.to_session_dict() if item.end is not None else None,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        raw = result.value
        payload = {
            "revision": result.revision,
            "source": to_json_value(raw["source"]),
            "start": _serialize_derive_endpoint(raw["start"]),
            "end": _serialize_derive_endpoint(raw["end"]),
            "source_start_m": raw["source_start_m"],
            "source_end_m": raw["source_end_m"],
            "length_m": raw["length_m"],
            "reversed": raw["reversed"],
            "coverage": to_json_value(raw["coverage"]),
            "preview_geometry": to_json_value(raw["preview_geometry"]),
            "can_submit": raw["can_submit"],
            "block_reason": raw["block_reason"],
            "review_role": raw.get("review_role",False),
            "inherited_role": raw.get("inherited_role"),
        }
        return DeriveSourcePreviewResponse.model_validate(payload)

    @router.post("/api/derive-source-confirm")
    def derive_source_confirm(item: DeriveSourceRequest) -> GraphCommandResponse:
        try:
            result = session.derive_source_edge(
                item.source_id,
                item.start.to_session_dict() if item.start is not None else None,
                item.end.to_session_dict() if item.end is not None else None,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return GraphCommandResponse(
            message=f"已从来源线 {item.source_id!r} 构造派生边 {result.value!r}",
            revision=result.revision,
        )

    @router.get("/api/topology-diagnostics")
    def topology_diagnostics(
        max_turn_angle_deg: float = Query(default=130.0, gt=0.0, le=180.0),
        short_edge_m: float = Query(default=60.0, gt=0.0, le=500.0),
    ) -> TopologyDiagnosticsResponse:
        with session.lock:
            payload = session.topology_diagnostics(
                max_turn_angle_deg=max_turn_angle_deg,
                short_edge_m=short_edge_m,
            )
            return TopologyDiagnosticsResponse.model_validate(
                {**to_json_value(payload), "revision": session.revision}
            )

    @router.post("/api/collapse-nodes-preview")
    def collapse_nodes_preview(item: CollapseNodesRequest) -> CollapseNodesPreviewResponse:
        try:
            result = session.collapse_nodes_preview(
                item.node_ids,
                item.hub_node_id,
                item.hub_position,
                max_turn_angle_deg=item.max_turn_angle_deg,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return CollapseNodesPreviewResponse.model_validate(
            {**to_json_value(result.value), "revision": result.revision}
        )

    @router.post("/api/collapse-nodes-confirm")
    def collapse_nodes_confirm(item: CollapseNodesRequest) -> GraphCommandResponse:
        try:
            result = session.collapse_nodes(
                item.node_ids,
                item.hub_node_id,
                item.hub_position,
                max_turn_angle_deg=item.max_turn_angle_deg,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return GraphCommandResponse(
            message=f"已塌缩简化 {len(item.node_ids)} 个节点，汇聚中心为 {result.value!r}",
            revision=result.revision,
        )

    @router.post("/api/delete-edge-preview")
    def delete_edge_preview(item: EdgeRequest) -> DeleteEdgePreviewResponse:
        result = session.derived_edge_removal_preview(
            *item.edge.as_tuple(), expected_revision=item.expected_revision
        )
        return DeleteEdgePreviewResponse.model_validate(
            {**result.value, "revision": result.revision}
        )

    @router.post("/api/delete-edge-confirm")
    def delete_edge_confirm(item: EdgeRequest) -> GraphCommandResponse:
        edge = item.edge.as_tuple()
        result = session.remove_derived_edge(*edge, expected_revision=item.expected_revision)
        return GraphCommandResponse(
            message=f"已删除派生边 {edge!r}，SourceEdge 保持不变",
            revision=result.revision,
        )

    @router.post("/api/delete-node-preview")
    def delete_node_preview(item: NodeDeletionRequest) -> DeleteNodePreviewResponse:
        try:
            result = session.node_deletion_plan(item.node, expected_revision=item.expected_revision)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return DeleteNodePreviewResponse.model_validate(
            {**result.value, "revision": result.revision}
        )

    @router.post("/api/delete-node-confirm")
    def delete_node_confirm(item: NodeDeletionRequest) -> GraphCommandResponse:
        try:
            result = session.remove_node_with_pairs(
                item.node,
                item.pair_ids,
                item.discard_unpaired,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return GraphCommandResponse(
            message=f"已按所选来源策略删除节点 {item.node!r}",
            revision=result.revision,
        )

    @router.post("/api/split-source-preview")
    def split_source_preview(item: SourceSplitRequest) -> SplitSourcePreviewResponse:
        try:
            result = session.source_split_preview(
                *item.edge.as_tuple(),
                item.longitude,
                item.latitude,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        value = to_json_value(result.value)
        value["revision"] = result.revision
        for candidate in value["candidates"]:
            candidate["id"] = candidate.pop("canonical_node_id")
        return SplitSourcePreviewResponse.model_validate(value)

    @router.post("/api/split-source-confirm")
    def split_source_confirm(item: SourceSplitRequest) -> GraphCommandResponse:
        try:
            node = session.split_source_edge(
                *item.edge.as_tuple(),
                item.longitude,
                item.latitude,
                item.osm_node_id,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return GraphCommandResponse(
            message=f"已在 SourceEdge 上使用节点 {node.value!r} 切分",
            revision=node.revision,
        )

    @router.post("/api/update-node")
    def update_node(item: UpdatedNodeAttributes) -> GraphCommandResponse:
        result = session.update_node_attributes(
            item.node, item.attributes, expected_revision=item.expected_revision
        )
        return GraphCommandResponse(
            message=f"已更新节点 {item.node!r} 的属性",
            revision=result.revision,
        )

    @router.post("/api/graph/edge-roles")
    def edge_roles(item: EdgeRolesRequest) -> GraphCommandResponse:
        try:
            result = session.set_edge_roles(
                [e.as_tuple() for e in item.edges],
                item.role,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return GraphCommandResponse(
            message=f"已更新 {result.value} 条滑行道用途", revision=result.revision
        )

    @router.post("/api/graph/routing-preview")
    def routing_preview(item: RoutingPreviewRequest) -> RoutingPreview:
        try:
            snapshot = session.routing_snapshot(
                [e.as_tuple() for e in item.edges],
                item.role,
                expected_revision=item.expected_revision,
            )
            rules = snapshot.routing_rules()
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return RoutingPreview(
            revision=item.expected_revision,
            edges=[
                PreviewEdge(
                    edge=_identity(e),
                    role=r.role,
                    effective=r.effective,
                    source=r.source,
                    root=r.root,
                    conflict=r.conflict,
                    arrival=[d[0] for d in r.arrival],
                    departure=[d[0] for d in r.departure],
                )
                for e, r in rules.edges.items()
            ],
            issues=[
                PreviewIssue(
                    code=i.code, blocking=i.blocking, edges=[_identity(e) for e in i.edges]
                )
                for i in rules.issues
            ],
        )

    @router.post("/api/update-edge")
    def update_edge(item: UpdatedEdgeAttributes) -> GraphCommandResponse:
        edge = item.edge.as_tuple()
        try:
            result = session.update_edge_attributes(
                *edge, item.attributes, expected_revision=item.expected_revision
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return GraphCommandResponse(message=f"已更新边 {edge!r} 的属性", revision=result.revision)

    @router.post("/api/stand-clusters/create")
    def create_stand_cluster(item: CreateStandClusterRequest) -> GraphCommandResponse:
        try:
            result = session.create_stand_cluster(
                [edge.as_tuple() for edge in item.edges],
                name=item.name,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        cluster = result.value
        label = f" #{cluster.c_id}（{cluster.name}）" if cluster.name else f" #{cluster.c_id}"
        return GraphCommandResponse(
            message=f"已新建机坪{label}，包含 {len(cluster.stands)} 条机位边",
            revision=result.revision,
        )

    @router.post("/api/stand-clusters/assign")
    def assign_stand_cluster(item: AssignStandClusterRequest) -> GraphCommandResponse:
        try:
            result = session.assign_stands_to_cluster(
                [edge.as_tuple() for edge in item.edges],
                item.c_id,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        if item.c_id is None:
            message = f"已将 {len(item.edges)} 条机位边移出机坪"
        else:
            message = f"已将 {len(item.edges)} 条机位边归入机坪 #{item.c_id}"
        return GraphCommandResponse(message=message, revision=result.revision)

    @router.post("/api/stand-clusters/rename")
    def rename_stand_cluster(item: RenameStandClusterRequest) -> GraphCommandResponse:
        try:
            result = session.rename_stand_cluster(
                item.c_id,
                item.name,
                expected_revision=item.expected_revision,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        label = result.value.name or f"Cluster #{item.c_id}"
        return GraphCommandResponse(
            message=f"已更新机坪 #{item.c_id} 名称为 {label}",
            revision=result.revision,
        )

    @router.post("/api/stand-clusters/delete")
    def delete_stand_cluster(item: DeleteStandClusterRequest) -> GraphCommandResponse:
        result = session.delete_stand_cluster(
            item.c_id,
            expected_revision=item.expected_revision,
        )
        return GraphCommandResponse(
            message=f"已删除机坪 #{item.c_id}",
            revision=result.revision,
        )

    @router.post("/api/save")
    def save(item: VersionedRequest) -> GraphCommandResponse:
        result = session.save(save_path, expected_revision=item.expected_revision)
        output = result.value
        return GraphCommandResponse(
            message=(
                f"已保存 {output}，共 {session.graph.number_of_nodes()} 个节点、"
                f"{session.graph.number_of_edges()} 条边"
            ),
            revision=result.revision,
        )

    @router.post("/api/undo")
    def undo(item: VersionedRequest) -> GraphCommandResponse:
        try:
            result = session.undo(expected_revision=item.expected_revision)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return GraphCommandResponse(message="已撤销上一步操作", revision=result.revision)

    @router.post("/api/finish")
    def finish(item: VersionedRequest) -> GraphCommandResponse:
        if on_finish is None:
            raise HTTPException(400, "当前为独立编辑模式")
        result = session.finish(save_path, on_finish, expected_revision=item.expected_revision)
        output = result.value
        return GraphCommandResponse(
            message=f"已保存 {output}，编辑完成，正在返回 AirportGraph",
            revision=result.revision,
        )

    return router
