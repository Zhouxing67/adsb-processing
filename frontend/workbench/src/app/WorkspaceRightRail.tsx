import type { EdgeProperties, GeoFeature, LineGeometry, SourceEdgeFeature, StandCluster, WorkbenchState } from '@/api/types';
import { formatClusterLabel } from '@/domain/features';
import { DeriveSourcePanel } from '@/features/graph-editor/DeriveSourcePanel';
import { FeatureDetails } from '@/features/graph-editor/FeatureDetails';
import { GraphDialog } from '@/features/graph-editor/GraphDialog';
import { Inspector } from '@/features/graph-editor/Inspector';
import type { LayerSettings } from '@/features/graph-editor/Inspector';
import { SourceEdgeDetails } from '@/features/graph-editor/SourceEdgeDetails';
import { StandClusterReviewPanel } from '@/features/graph-editor/StandClusterReviewPanel';
import type { useDeriveSourceController } from '@/features/graph-editor/useDeriveSourceController';
import type { useGraphEditorMachine } from '@/features/graph-editor/useGraphEditorMachine';
import { RouteAnomaliesPanel } from '@/features/routes/RouteAnomaliesPanel';
import { RouteCoveragePanel } from '@/features/routes/RouteCoveragePanel';
import { RouteFlightsPanel } from '@/features/routes/RouteFlightsPanel';
import { useWorkbench } from './WorkbenchContext';

interface WorkspaceRightRailProps {
  state: WorkbenchState;
  editor: ReturnType<typeof useGraphEditorMachine>;
  derive: ReturnType<typeof useDeriveSourceController>;
  inspectedSourceEdge: SourceEdgeFeature | null;
  sourceEdgeCount?: number;
  reviewedCluster: StandCluster | null;
  reviewedClusterEdges: GeoFeature<LineGeometry, EdgeProperties>[];
  graphEditing: boolean;
  splitView: boolean;
  layers: LayerSettings;
  onLayers(value: LayerSettings): void;
  onFocusStand(standRef: string): void;
  onFocusCluster(clusterId: number): void;
  onSelectClusterEdge(edge: GeoFeature<LineGeometry, EdgeProperties>): void;
  onCloseClusterReview(): void;
  onOpenFlightDetail(key: string): Promise<void>;
  onEnsureDualOverlay(): void;
  onClearInspectedClusterEdges(): void;
}

export function WorkspaceRightRail({
  state,
  editor,
  derive,
  inspectedSourceEdge,
  sourceEdgeCount,
  reviewedCluster,
  reviewedClusterEdges,
  graphEditing,
  splitView,
  layers,
  onLayers,
  onFocusStand,
  onFocusCluster,
  onSelectClusterEdge,
  onCloseClusterReview,
  onOpenFlightDetail,
  onEnsureDualOverlay,
  onClearInspectedClusterEdges,
}: WorkspaceRightRailProps) {
  const wb = useWorkbench();

  if (editor.dialog) {
    return (
      <GraphDialog
        dialog={editor.dialog}
        collapsePickingHub={editor.collapsePickingHub}
        onToggleCollapsePickHub={editor.setCollapsePickingHub}
        onRepreviewCollapse={editor.previewCollapse}
        onClose={editor.reset}
        onPreview={editor.setPreviewOverlays}
        onConfirm={editor.confirmDialog}
      />
    );
  }
  if (derive.preview) {
    return (
      <DeriveSourcePanel
        preview={derive.preview}
        pickMode={derive.pickMode}
        busy={wb.busy}
        onPickModeChange={derive.setPickMode}
        onUseWholeLine={derive.useWholeLine}
        onApplyInterval={derive.applyInterval}
        onUpdateEndpoint={derive.updateEndpoint}
        onConfirm={() => void derive.confirm()}
        onCancel={derive.cancel}
      />
    );
  }
  if (inspectedSourceEdge) {
    return (
      <SourceEdgeDetails
        sourceEdge={inspectedSourceEdge}
        canEdit={Boolean(state.capabilities.can_edit_graph && graphEditing)}
        onStartDerive={derive.startDeriveFromInspected}
        onClose={derive.clearInspectedSource}
      />
    );
  }
  if (wb.inspectedRouteId) {
    return (
      <RouteFlightsPanel
        routeId={wb.inspectedRouteId}
        splitView={splitView}
        onOpenDetail={onOpenFlightDetail}
        onEnsureOverlay={onEnsureDualOverlay}
        onClose={() => wb.dispatch({ type: 'inspect-route-flights', routeId: null })}
      />
    );
  }
  if (wb.anomaliesOpen && wb.routeAnomalyResult) {
    return (
      <RouteAnomaliesPanel
        result={wb.routeAnomalyResult}
        splitView={splitView}
        onClose={() => wb.dispatch({ type: 'panel', panel: 'anomaliesOpen', value: false })}
      />
    );
  }
  if (wb.coverageOpen) {
    return (
      <RouteCoveragePanel
        onFocusStand={onFocusStand}
        onFocusCluster={onFocusCluster}
        onClose={() => {
          onClearInspectedClusterEdges();
          wb.dispatch({ type: 'panel', panel: 'coverageOpen', value: false });
        }}
      />
    );
  }
  if (wb.selected && wb.detailsOpen) {
    return (
      <FeatureDetails
        backLabel={reviewedCluster ? formatClusterLabel(reviewedCluster) : undefined}
        onBack={reviewedCluster ? () => wb.dispatch({ type: 'selected', value: null }) : undefined}
      />
    );
  }
  if (reviewedCluster) {
    return (
      <StandClusterReviewPanel
        cluster={reviewedCluster}
        edges={reviewedClusterEdges}
        onSelectEdge={onSelectClusterEdge}
        onClose={onCloseClusterReview}
      />
    );
  }
  return (
    <Inspector
      state={state}
      layers={layers}
      onLayers={onLayers}
      sourceEdgeCount={sourceEdgeCount}
      onFocusCluster={onFocusCluster}
    />
  );
}
