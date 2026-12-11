import { surfaceBrowseActions } from '@/state/map/useSurfaceBrowseStore';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { useGraphCommands } from '@/features/graph-editor/useGraphCommands';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { showStatus } from '@/state/notifications/useStatusStore';
import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import type { GraphPostInput, GraphPostPath } from '../../api/client';
import type {
  EdgeIdentity,
  EdgeProperties,
  GeoFeature,
  LineGeometry,
  NodeId,
  NodeProperties,
  PointGeometry,
  SelectedFeature,
} from '../../api/types';

import type { EditorTool } from '@/state/workbench/types';
import { isNodeFeature as isNode, isParkingEdgeFeature, isSameEdge } from '../../domain/features';
import { nearestPointOnPolyline } from '../../domain/geometry';
import type { Aeroway } from '../../domain/properties';
import type { MapPreviewLine } from '../map/types';
import type { GraphDialogState } from './types';

type DrawPoint = [number, number];
type IdleState = { phase: 'idle'; tool: EditorTool; selection: []; drawPoints: []; dialog: null; previewOverlays: MapPreviewLine[] };
type SelectingState = { phase: 'selecting'; tool: EditorTool; selection: SelectedFeature[]; drawPoints: DrawPoint[]; dialog: null; previewOverlays: MapPreviewLine[] };
type ConfirmingState = { phase: 'confirming'; tool: EditorTool; selection: SelectedFeature[]; drawPoints: DrawPoint[]; dialog: GraphDialogState; previewOverlays: MapPreviewLine[] };
export type GraphEditorState = IdleState | SelectingState | ConfirmingState;

type MachineEvent =
  | { type: 'RESET'; tool: EditorTool }
  | { type: 'SELECT'; selection: SelectedFeature[] }
  | { type: 'ADD_POINT'; point: DrawPoint }
  | { type: 'UNDO_POINT' }
  | { type: 'OPEN_DIALOG'; dialog: GraphDialogState }
  | { type: 'SET_PREVIEW'; overlays: MapPreviewLine[] };

function idle(tool: EditorTool): IdleState { return { phase: 'idle', tool, selection: [], drawPoints: [], dialog: null, previewOverlays: [] }; }

export function graphEditorReducer(state: GraphEditorState, event: MachineEvent): GraphEditorState {
  switch (event.type) {
    case 'RESET': return idle(event.tool);
    case 'SELECT': return event.selection.length ? { phase: 'selecting', tool: state.tool, selection: event.selection, drawPoints: state.drawPoints, dialog: null, previewOverlays: [] } : idle(state.tool);
    case 'ADD_POINT': return state.phase === 'selecting' ? { ...state, drawPoints: [...state.drawPoints, event.point] } : state;
    case 'UNDO_POINT': return state.phase === 'selecting' ? { ...state, drawPoints: state.drawPoints.slice(0, -1) } : state;
    case 'OPEN_DIALOG': return { phase: 'confirming', tool: state.tool, selection: state.selection, drawPoints: state.drawPoints, dialog: event.dialog, previewOverlays: [] };
    case 'SET_PREVIEW': return state.phase === 'confirming' ? { ...state, previewOverlays: event.overlays } : state;
  }
}

export function useGraphEditorMachine() {
  const editorTool = useEditorStore(store => store.tool);
  const workbenchState = useWorkbenchState();
  const graphConflictVersion = useEditorStore(store => store.graphConflictVersion);
  const { runGraphCommand, previewGraphCommand, cancelGraphPreview } = useGraphCommands();

  const [machine, send] = useReducer(graphEditorReducer, editorTool, idle);
  const [drawAeroway, setDrawAeroway] = useState<Aeroway>('taxiway');
  const [drawRef, setDrawRef] = useState('');
  const [drawAddNodeMode, setDrawAddNodeMode] = useState(false);
  const [clusterBoxSelect, setClusterBoxSelect] = useState(false);
  const [collapseBoxSelect, setCollapseBoxSelect] = useState(false);
  const [collapsePickingHub, setCollapsePickingHub] = useState(false);
  const pendingCollapseRef = useRef<{ nodeIds: NodeId[]; autoPreview: boolean } | null>(null);

  const openDialog = useCallback((dialog: GraphDialogState) => send({ type: 'OPEN_DIALOG', dialog }), []);

  const previewCollapse = useCallback(
    async (
      nodeIds: NodeId[],
      hubNodeId: NodeId | null = null,
      hubPosition: [number, number] | null = null,
    ) => {
      if (nodeIds.length < 2) {
        showStatus('至少选择 2 个节点以简化拓扑');
        return;
      }
      const preview = await previewGraphCommand('/api/collapse-nodes-preview', {
        node_ids: nodeIds,
        hub_node_id: hubNodeId,
        hub_position: hubPosition,
        max_turn_angle_deg: 130,
      });
      if (preview) {
        setCollapsePickingHub(false);
        openDialog({ kind: 'collapse', preview });
      }
    },
    [previewGraphCommand, openDialog],
  );

  const nodesFeaturesRef = useRef(workbenchState?.nodes.features);
  const previewCollapseRef = useRef(previewCollapse);
  useEffect(() => {
    nodesFeaturesRef.current = workbenchState?.nodes.features;
    previewCollapseRef.current = previewCollapse;
  }, [workbenchState?.nodes.features, previewCollapse]);

  useEffect(() => {
    send({ type: 'RESET', tool: editorTool });
    if (editorTool !== 'draw') setDrawAddNodeMode(false);
    if (editorTool !== 'cluster') setClusterBoxSelect(false);
    if (editorTool !== 'collapse') {
      setCollapseBoxSelect(false);
      setCollapsePickingHub(false);
    } else if (pendingCollapseRef.current) {
      const pending = pendingCollapseRef.current;
      pendingCollapseRef.current = null;
      const idSet = new Set(pending.nodeIds);
      const matched = (nodesFeaturesRef.current ?? []).filter(node => idSet.has(node.properties.id));
      if (matched.length > 0) {
        send({ type: 'SELECT', selection: matched });
        surfaceBrowseActions.focusFeature(matched[0]);
        if (pending.autoPreview && matched.length >= 2) {
          void previewCollapseRef.current(matched.map(item => item.properties.id));
        }
      }
    }
  }, [editorTool, graphConflictVersion]);

  const reset = useCallback(() => {
    cancelGraphPreview();
    setCollapsePickingHub(false);
    send({ type: 'RESET', tool: editorTool });
    surfaceBrowseActions.selectFeature({ value: null });
  }, [editorTool, cancelGraphPreview]);
  const confirmDialog = useCallback(async <P extends GraphPostPath,>(path: P, body: GraphPostInput<P>) => {
    if (await runGraphCommand(path, body) !== null) reset();
  }, [runGraphCommand, reset]);

  const handleFeature = useCallback(async (feature: SelectedFeature, clickPoint?: [number, number]) => {
    const state = workbenchState;
    if (!state?.capabilities.can_edit_graph || editorTool === 'inspect') { surfaceBrowseActions.selectFeature({ value: feature }); return; }
    if (editorTool === 'delete') {
      if (isNode(feature)) {
        const preview = await previewGraphCommand('/api/delete-node-preview', { node: feature.properties.id, pair_ids: [], discard_unpaired: false });
        if (preview) openDialog({ kind: 'delete-node', preview, node: feature.properties.id });
      } else {
        const preview = await previewGraphCommand('/api/delete-edge-preview', { edge: feature.properties.id });
        if (preview) openDialog({ kind: 'delete-edge', preview, edge: feature.properties.id });
      }
      return;
    }
    if (editorTool === 'split') {
      if (!isNode(feature)) {
        const currentEdge =
          (machine.phase === 'selecting' || machine.phase === 'confirming') &&
          machine.selection.length &&
          !isNode(machine.selection[0])
            ? (machine.selection[0] as GeoFeature<LineGeometry, EdgeProperties>)
            : null;
        const sameEdge = currentEdge !== null && isSameEdge(currentEdge.properties, feature.properties);
        if (sameEdge && clickPoint) {
          const [longitude, latitude] = clickPoint;
          const preview = await previewGraphCommand('/api/split-source-preview', {
            edge: feature.properties.id,
            longitude,
            latitude,
            osm_node_id: null,
          });
          if (preview) openDialog({ kind: 'split', preview, edge: feature.properties.id, longitude, latitude });
          return;
        }
        send({ type: 'SELECT', selection: [feature] });
        showStatus('已选择目标边，请点击边上或附近切分位置');
      }
      return;
    }
    if (editorTool === 'collapse') {
      if (collapsePickingHub && machine.dialog?.kind === 'collapse') {
        const currentIds = machine.dialog.preview.node_ids;
        if (isNode(feature)) {
          if (currentIds.includes(feature.properties.id)) {
            await previewCollapse(currentIds, feature.properties.id, null);
          } else {
            await previewCollapse(currentIds, null, feature.geometry.coordinates);
          }
          return;
        }
        if (clickPoint) {
          const snapped = nearestPointOnPolyline(clickPoint, feature.geometry.coordinates);
          await previewCollapse(currentIds, null, snapped);
          return;
        }
      }
      if (!isNode(feature)) return;
      const exists = machine.selection.some(item => isNode(item) && item.properties.id === feature.properties.id);
      const selection = exists
        ? machine.selection.filter(item => !(isNode(item) && item.properties.id === feature.properties.id))
        : [...machine.selection, feature];
      send({ type: 'SELECT', selection });
      showStatus(selection.length
          ? `已选择 ${selection.length} 个待塌缩节点。点击「预览简化」检查转角并确认`
          : '点击或按住 Shift 框选待塌缩节点');
      return;
    }
    if (editorTool === 'draw') {
      if (!isNode(feature)) return;
      if (!machine.selection.length) { send({ type: 'SELECT', selection: [feature] }); showStatus('已选择起点，请选择终点'); return; }
      const start = machine.selection[0] as GeoFeature<PointGeometry, NodeProperties>;
      if (start.properties.id === feature.properties.id) {
        showStatus('起点和终点不能相同');
        return;
      }
      const ref = drawRef.trim() || null;
      const result = await runGraphCommand('/api/draw-connection', { start: start.properties.id, end: feature.properties.id, intermediate_points: machine.drawPoints, aeroway: drawAeroway, ref });
      if (result !== null) { setDrawRef(''); reset(); }
      return;
    }
    if (editorTool === 'cluster') {
      if (!isParkingEdgeFeature(feature)) {
        showStatus('请选择停机位边进行聚类');
        return;
      }
      const matchesTarget = (item: SelectedFeature) => !isNode(item) && isSameEdge(item.properties, feature.properties);
      const exists = machine.selection.some(matchesTarget);
      const selection = exists
        ? machine.selection.filter(item => !matchesTarget(item))
        : [...machine.selection, feature];
      send({ type: 'SELECT', selection });
      showStatus(selection.length
          ? `已选择 ${selection.length} 条机位边，可新建类别或加入已有类别`
          : '点击多条机位边加入新类别或已有类别');
      return;
    }
  }, [editorTool, workbenchState, machine.phase, machine.selection, machine.drawPoints, machine.dialog, collapsePickingHub, drawAeroway, drawRef, previewGraphCommand, runGraphCommand, openDialog, previewCollapse, reset]);

  const handleMapClick = useCallback(async (longitude: number, latitude: number) => {
    if (editorTool === 'collapse' && collapsePickingHub && machine.dialog?.kind === 'collapse') {
      await previewCollapse(machine.dialog.preview.node_ids, null, [longitude, latitude]);
      return;
    }
    if (editorTool === 'draw') {
      if (machine.phase === 'idle' && drawAddNodeMode) {
        await runGraphCommand('/api/add-node', { longitude, latitude });
        return;
      }
      if (machine.phase === 'selecting') {
        send({ type: 'ADD_POINT', point: [longitude, latitude] });
        showStatus(`已添加 ${machine.drawPoints.length + 1} 个点`);
      }
    }
    if (
      editorTool === 'split' &&
      (machine.phase === 'selecting' || machine.phase === 'confirming') &&
      machine.selection.length &&
      !isNode(machine.selection[0])
    ) {
      const edge = machine.selection[0] as GeoFeature<LineGeometry, EdgeProperties>;
      const preview = await previewGraphCommand('/api/split-source-preview', { edge: edge.properties.id, longitude, latitude, osm_node_id: null });
      if (preview) openDialog({ kind: 'split', preview, edge: edge.properties.id, longitude, latitude });
    }
  }, [editorTool, machine, drawAddNodeMode, runGraphCommand, previewGraphCommand, collapsePickingHub, previewCollapse, openDialog]);

  const collapseNodeIds = machine.selection.reduce<NodeId[]>((ids, item) => {
    if (isNode(item)) ids.push(item.properties.id);
    return ids;
  }, []);
  const clusterEdges = machine.selection.reduce<EdgeIdentity[]>((edges, item) => {
    if (isParkingEdgeFeature(item)) edges.push(item.properties.id);
    return edges;
  }, []);
  const addCollapseNodes = useCallback((incoming: SelectedFeature[]) => {
    const nodeIncoming = incoming.filter(isNode);
    if (!nodeIncoming.length) {
      showStatus('框选区域内未找到图节点');
      return;
    }
    const next = [...machine.selection];
    let added = 0;
    for (const candidate of nodeIncoming) {
      const already = next.some(item => isNode(item) && item.properties.id === candidate.properties.id);
      if (!already) {
        next.push(candidate);
        added += 1;
      }
    }
    if (added > 0) send({ type: 'SELECT', selection: next });
    showStatus(added > 0
          ? `框选新增 ${added} 个节点，共已选 ${next.length} 个待塌缩节点`
          : `框选区域内 ${nodeIncoming.length} 个节点均已在选择中（共 ${next.length} 个）`);
  }, [machine.selection]);
  const loadNodesForCollapse = useCallback((nodeIds: NodeId[], autoPreview = true) => {
    setCollapsePickingHub(false);
    if (editorTool !== 'collapse') {
      pendingCollapseRef.current = { nodeIds, autoPreview };
      editorActions.setTool('collapse');
      return;
    }
    surfaceBrowseActions.selectFeature({ value: null });
    const idSet = new Set(nodeIds);
    const matched = (workbenchState?.nodes.features ?? []).filter(node => idSet.has(node.properties.id));
    if (matched.length > 0) {
      send({ type: 'SELECT', selection: matched });
      surfaceBrowseActions.focusFeature(matched[0]);
      if (autoPreview && matched.length >= 2) {
        void previewCollapse(matched.map(item => item.properties.id));
      }
    }
  }, [editorTool, workbenchState?.nodes.features, previewCollapse]);
  const addClusterFeatures = useCallback((incoming: SelectedFeature[]) => {
    const parkingIncoming = incoming.filter(isParkingEdgeFeature);
    if (!parkingIncoming.length) {
      showStatus('框选区域内未找到停机位边');
      return;
    }
    const next = [...machine.selection];
    let added = 0;
    for (const candidate of parkingIncoming) {
      if (isNode(candidate)) continue;
      const already = next.some(item => !isNode(item) && isSameEdge(item.properties, candidate.properties));
      if (!already) {
        next.push(candidate);
        added += 1;
      }
    }
    if (added > 0) send({ type: 'SELECT', selection: next });
    showStatus(added > 0
          ? `框选新增 ${added} 条，共已选 ${next.length} 条机位边`
          : `框选区域内 ${parkingIncoming.length} 条机位边均已在选择中（共 ${next.length} 条）`);
  }, [machine.selection]);
  const createCluster = useCallback(async (name: string): Promise<boolean> => {
    if (!clusterEdges.length) return false;
    if (await runGraphCommand('/api/stand-clusters/create', { edges: clusterEdges, name: name.trim() || null }) !== null) {
      reset();
      return true;
    }
    return false;
  }, [clusterEdges, runGraphCommand, reset]);
  const assignCluster = useCallback(async (cId: number | null): Promise<boolean> => {
    if (!clusterEdges.length) return false;
    if (await runGraphCommand('/api/stand-clusters/assign', { edges: clusterEdges, c_id: cId }) !== null) {
      reset();
      return true;
    }
    return false;
  }, [clusterEdges, runGraphCommand, reset]);
  const undoDrawPoint = useCallback(() => send({ type: 'UNDO_POINT' }), []);
  const finishStubConnection = useCallback(async () => {
    if (editorTool !== 'draw' || machine.phase !== 'selecting' || !machine.selection.length || !machine.drawPoints.length) {
      return;
    }
    const start = machine.selection[0];
    if (!isNode(start)) return;
    const endPosition = machine.drawPoints[machine.drawPoints.length - 1];
    const intermediatePoints = machine.drawPoints.slice(0, -1);
    const ref = drawRef.trim() || null;
    const result = await runGraphCommand('/api/draw-connection', {
      start: start.properties.id,
      end: null,
      end_position: endPosition,
      intermediate_points: intermediatePoints,
      aeroway: drawAeroway,
      ref,
    });
    if (result !== null) {
      setDrawRef('');
      reset();
    }
  }, [editorTool, machine.phase, machine.selection, machine.drawPoints, drawAeroway, drawRef, runGraphCommand, reset]);
  const setPreviewOverlays = useCallback((overlays: MapPreviewLine[]) => send({ type: 'SET_PREVIEW', overlays }), []);

  return {
    state: machine,
    selection: machine.selection,
    drawPoints: machine.drawPoints,
    drawAeroway,
    setDrawAeroway,
    drawRef,
    setDrawRef,
    drawAddNodeMode,
    setDrawAddNodeMode,
    clusterBoxSelect,
    setClusterBoxSelect,
    collapseBoxSelect,
    setCollapseBoxSelect,
    collapsePickingHub,
    setCollapsePickingHub,
    dialog: machine.dialog,
    previewOverlays: machine.previewOverlays,
    collapseNodeIds,
    clusterEdges,
    handleFeature,
    handleMapClick,
    addCollapseNodes,
    loadNodesForCollapse,
    previewCollapse,
    addClusterFeatures,
    reset,
    createCluster,
    assignCluster,
    confirmDialog,
    undoDrawPoint,
    finishStubConnection,
    setPreviewOverlays,
  };
}
