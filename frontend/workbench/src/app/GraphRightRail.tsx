import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import type { EdgeProperties, GeoFeature, LineGeometry, SourceEdgeFeature, StandCluster, WorkbenchState } from '@/api/types';
import { formatClusterLabel } from '@/domain/features';
import { DeriveSourcePanel } from '@/features/graph-editor/DeriveSourcePanel';
import { FeatureDetails } from '@/features/surface/FeatureDetails';
import { GraphDialog } from '@/features/graph-editor/GraphDialog';
import { SourceEdgeDetails } from '@/features/surface/SourceEdgeDetails';
import { StandClusterReviewPanel } from '@/features/surface/StandClusterReviewPanel';
import type { useDeriveSourceController } from '@/features/graph-editor/useDeriveSourceController';
import { useGraphBusy } from '@/features/graph-editor/useGraphCommands';
import type { useGraphEditorMachine } from '@/features/graph-editor/useGraphEditorMachine';


interface GraphRightRailProps {
  state: WorkbenchState;
  editor: ReturnType<typeof useGraphEditorMachine>;
  derive: ReturnType<typeof useDeriveSourceController>;
  inspectedSourceEdge: SourceEdgeFeature | null;
  reviewedCluster: StandCluster | null;
  reviewedClusterEdges: GeoFeature<LineGeometry, EdgeProperties>[];
  graphEditing: boolean;
  onFocusClusterEdge(edge: GeoFeature<LineGeometry, EdgeProperties>): void;
  onSelectClusterEdge(edge: GeoFeature<LineGeometry, EdgeProperties>): void;
  onCloseClusterReview(): void;
}

export function GraphRightRail({
  state,
  editor,
  derive,
  inspectedSourceEdge,
  reviewedCluster,
  reviewedClusterEdges,
  graphEditing,
  onFocusClusterEdge,
  onSelectClusterEdge,
  onCloseClusterReview,
}: GraphRightRailProps) {
  const graphBusy = useGraphBusy();
  const selectedFeature = useSurfaceBrowseStore(store => store.selected);
  const detailsOpen = useSurfaceBrowseStore(store => store.detailsOpen);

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
        busy={graphBusy}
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
  if (selectedFeature && detailsOpen) {
    return (
      <FeatureDetails
        backLabel={reviewedCluster ? formatClusterLabel(reviewedCluster) : undefined}
        onBack={reviewedCluster ? () => surfaceBrowseActions.selectFeature({ value: null }) : undefined}
      />
    );
  }
  if (reviewedCluster) {
    return (
      <StandClusterReviewPanel
        cluster={reviewedCluster}
        edges={reviewedClusterEdges}
        onSelectEdge={onSelectClusterEdge}
        onFocusEdge={onFocusClusterEdge}
        onClose={onCloseClusterReview}
      />
    );
  }
  return null;
}
