import type { SourceEdgeFeature } from '@/api/types';
import { DeriveSourcePanel } from '@/features/graph-editor/DeriveSourcePanel';
import { GraphDialog } from '@/features/graph-editor/GraphDialog';
import { SourceEdgeDetails } from '@/features/surface/SourceEdgeDetails';
import type { useDeriveSourceController } from '@/features/graph-editor/useDeriveSourceController';
import type { useGraphEditorMachine } from '@/features/graph-editor/useGraphEditorMachine';

interface GraphInspectorOptions {
  editor: ReturnType<typeof useGraphEditorMachine>;
  derive: ReturnType<typeof useDeriveSourceController>;
  inspectedSourceEdge: SourceEdgeFeature | null;
  canEdit: boolean;
  graphBusy: boolean;
}

export function getGraphInspector({
  editor,
  derive,
  inspectedSourceEdge,
  canEdit,
  graphBusy,
}: GraphInspectorOptions) {
  if (editor.dialog) {
    return { exclusive: true, id: 'dialog:' + editor.dialog.kind, content: (
      <GraphDialog
        dialog={editor.dialog}
        collapsePickingHub={editor.collapsePickingHub}
        onToggleCollapsePickHub={editor.setCollapsePickingHub}
        onRepreviewCollapse={editor.previewCollapse}
        onClose={editor.reset}
        onPreview={editor.setPreviewOverlays}
        onConfirm={editor.confirmDialog}
      />
    ) };
  }
  if (derive.preview) {
    return { exclusive: true, id: 'derive:' + derive.preview.source.source_id, content: (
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
    ) };
  }
  if (inspectedSourceEdge) {
    return { id: 'source:' + inspectedSourceEdge.properties.source_id, content: (
      <SourceEdgeDetails
        sourceEdge={inspectedSourceEdge}
        canEdit={canEdit}
        onStartDerive={derive.startDeriveFromInspected}
        onClose={derive.clearInspectedSource}
      />
    ) };
  }
  return null;
}
