import { useGraphWorkspaceLayout } from './useWorkspaceLayout';
import { useEffect } from 'react';
import { globalShortcutRegistry } from '@/components/ui/keyboard-shortcuts-core';
import { LoadingOverlay } from '@/components/ui/workbench-shell';
import { GraphLeftRail } from '@/features/graph-editor/GraphLeftRail';
import { GraphHeaderActions } from '@/features/graph-editor/GraphHeaderActions';
import { useGraphCommands, useGraphBusy } from '@/features/graph-editor/useGraphCommands';
import { useGraphEditorMachine } from '@/features/graph-editor/useGraphEditorMachine';
import { useDeriveSourceController, useSourceEdgesLayer } from '@/features/graph-editor/useDeriveSourceController';
import { useGraphLifecycle } from '@/features/graph-editor/useGraphLifecycle';
import { SurfaceEditingContext } from '@/features/surface/SurfaceEditing';
import { GraphStatusBar, LoadingFallback } from '@/features/layout/WorkspaceFooter';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { GraphMapPane } from './GraphMapPane';
import { RoutingPanel, useRoutingEditor } from '@/features/graph-editor/RoutingPanel';
import { useSurfaceInspector } from './SurfaceInspector';
import { getGraphInspector } from './GraphRightRail';
import { WorkspaceShell } from './WorkspaceShell';
import { useSurfaceWorkspace, useSurfaceFocus } from './useSurfaceWorkspace';

export function GraphWorkspace() {
  useEffect(() => { globalShortcutRegistry.setContext('map'); }, []);
  const editor = useGraphEditorMachine();
  const derive = useDeriveSourceController();
  const busy = useGraphBusy();
  const commands = useGraphCommands();
  const unsaved = useGraphLifecycle();
  const tool = useEditorStore(store => store.tool);
  const surface = useSurfaceWorkspace();
  const { state, topology } = surface;
  const routing = useRoutingEditor(state, tool === 'routing');
  const layout = useGraphWorkspaceLayout({ topologyOpen: surface.topologyOpen });
  const { focus, highlightOverlays } = useSurfaceFocus(surface);
  const surfaceInspector = useSurfaceInspector(focus);
  const showSourceEdges = layout.layers.sourceEdges || tool === 'derive';
  const { sourceEdges, inspectedSourceEdge } = useSourceEdgesLayer(state?.revision, showSourceEdges,
    derive.inspectedSourceId, derive.clearInspectedSource, derive.clearOverlaps);
  if (!state) return <LoadingFallback />;
  const inspector = tool === 'routing'
    ? { id: 'routing', content: <RoutingPanel state={state} editor={routing} /> }
    : getGraphInspector({
        editor, derive, inspectedSourceEdge, graphBusy: busy,
        canEdit: Boolean(state.capabilities.can_edit_graph && layout.graphEditing),
      }) ?? surfaceInspector;
  const loadCollapse = (ids: string[], auto: boolean) => {
    topology.resetForCollapse(); layout.setGraphEditing(true);
    editor.loadNodesForCollapse(ids, auto);
  };
  return <SurfaceEditingContext.Provider value={{ ...commands, busy }}>
    <WorkspaceShell layout={layout} hasUnsavedChanges={unsaved}
      headerActions={<GraphHeaderActions editing={layout.graphEditing} />}
      left={layout.leftOpen && <GraphLeftRail state={state} layers={layout.layers} onLayers={layout.setLayers}
        sourceEdgeCount={sourceEdges?.features.length} activeClusterId={topology.reviewedClusterId}
        onFocusCluster={focus.handleInspectCluster} angleMeasureActive={topology.angleMeasureActive}
        angleEdges={topology.angleEdges} onToggleAngleMeasure={topology.toggleAngleMeasure}
        onClearAngleEdges={topology.clearAngleEdges} onSetMapHighlight={topology.setMapHighlight}
        onReviewCluster={focus.handleReviewCluster} onLoadCollapse={loadCollapse} />}
      right={inspector}
      footer={<GraphStatusBar />}
      overlay={busy && <LoadingOverlay className="z-[1500] cursor-wait bg-background/35" />}>
      <GraphMapPane routing={routing} active state={state} layers={layout.layers} showSourceEdges={showSourceEdges} sourceEdges={sourceEdges}
        graphEditing={layout.graphEditing} zoomLocked={layout.zoomLocked} angleEdges={topology.angleEdges}
        highlightOverlays={highlightOverlays} suppressIncidentHighlight={Boolean(topology.mapHighlight.suppressIncident)}
        editor={editor} derive={derive} onToggleEditing={() => {
          layout.setGraphEditing(value => !value);
          if (layout.graphEditing) { editorActions.setTool('inspect'); editor.reset(); }
        }} onToggleZoomLocked={() => layout.setZoomLocked(value => !value)}
        onPickAngleEdge={topology.pickAngleEdge} />
    </WorkspaceShell>
  </SurfaceEditingContext.Provider>;
}
