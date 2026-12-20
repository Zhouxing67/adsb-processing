import { HotkeysProvider } from '@tanstack/react-hotkeys';
import { shortcutActions, hotkeyDefaults } from '@/domain/shortcuts';
import { useEffect, useState } from 'react';
import { GraphDialog } from '../../src/features/graph-editor/GraphDialog';
import { WorkspaceShell } from '../../src/app/WorkspaceShell';
import { useGraphWorkspaceLayout } from '../../src/app/useWorkspaceLayout';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { workbenchQueryKeys } from '../../src/api/workbenchQueries';
import type { WorkbenchState } from '../../src/api/types';
import { Button } from '../../src/components/ui/button';
import { TooltipProvider } from '../../src/components/ui/tooltip';
import { useGraphBusy } from '../../src/features/graph-editor/useGraphCommands';
import { useEditorStore } from '../../src/state/editor/useEditorStore';
import { useStatusStore } from '../../src/state/notifications/useStatusStore';
import { useDeriveSourceController } from '../../src/features/graph-editor/useDeriveSourceController';
import { TopologyDiagnosticsSection } from '../../src/features/surface/TopologyDiagnosticsSection';
import { editorActions } from '../../src/state/editor/useEditorStore';
import { surfaceBrowseActions } from '../../src/state/map/useSurfaceBrowseStore';
import type { DiagnosticGroup } from '../../src/features/surface/TopologyDiagnosticsSection';
import '../../src/styles/index.css';

const flight = new URLSearchParams(location.search).has('flight');
const state: WorkbenchState = {
  graph_id: 'graph', revision: 1, flight_mode: flight,
  capabilities: { can_edit_graph: !flight },
  nodes: { type: 'FeatureCollection', features: [] }, edges: { type: 'FeatureCollection', features: [] },
  node_count: 0, edge_count: 0, flight_count: 0, stand_clusters: [], can_undo: false, can_finish: false, save_path: '',
  topology: { component_count: 0, largest_component: 0, dangling_count: 0, components: [] },
};
const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
client.setQueryData(workbenchQueryKeys.state(), state);
surfaceBrowseActions.setPanel({ panel: 'topologyOpen', value: true });
function Preview() {
  const controller = useDeriveSourceController();
  const busy = useGraphBusy();
  const conflict = useEditorStore(store => store.graphConflictVersion);
  const error = useStatusStore(store => store.error);
  const status = useStatusStore(store => store.status);
  const [settled, setSettled] = useState(0);
  const [confirmed, setConfirmed] = useState(0);
  const start = (id: string) => {
    editorActions.setTool('derive');
    void controller.selectSourceEdge(id).then(() => setSettled(count => count + 1));
  };
  return <>
    {busy && <div data-testid="busy-overlay">busy</div>}
    <output data-testid="conflict">{conflict}</output>
    <output data-testid="global-error">{error}</output><output data-testid="global-status">{status}</output>
    <Button onClick={() => start('A')}>preview A</Button><Button onClick={() => start('B')}>preview B</Button>
    <Button onClick={controller.cancel}>cancel</Button>
    <Button onClick={() => editorActions.setTool('inspect')}>switch tool</Button>
    <Button onClick={() => { editorActions.setTool('inspect'); editorActions.setTool('derive'); }}>switch back</Button>
    <Button onClick={editorActions.cancelConflict}>conflict</Button>
    <Button onClick={() => void controller.confirm().then(() => setConfirmed(count => count + 1))}>confirm</Button>
    <output data-testid="preview">{controller.preview ? controller.sourceId : 'none'}</output>
    <output data-testid="can-submit">{String(Boolean(controller.preview?.can_submit))}</output>
    <output data-testid="pick-mode">{controller.pickMode}</output>
    <output data-testid="settled">{settled}</output><output data-testid="confirmed">{confirmed}</output>
  </>;
}
function Confirmation() {
  const layout = useGraphWorkspaceLayout({ topologyOpen: false });
  const [decision, setDecision] = useState('pending');
  const content = <GraphDialog dialog={{
    kind: 'delete-edge', edge: { u: '1', v: '2', key: 0 },
    preview: { edge: '1—2[0]', endpoints: ['1', '2'], revision: 1, source_preserved: true, source_segments: [] },
  }} onPreview={() => {}} onClose={() => setDecision('cancelled')} onConfirm={async () => setDecision('confirmed')} />;
  return <WorkspaceShell layout={layout} left={null} footer={null}
    right={decision === 'pending' ? { id: 'delete-edge', exclusive: true, content } : null}>
    <div data-testid="canvas" className="h-full"><output data-testid="decision">{decision}</output></div>
  </WorkspaceShell>;
}

function Diagnostics() {
  useEffect(() => { document.getElementById('root')?.setAttribute('data-ready', 'true'); }, []);
  const [open, setOpen] = useState<DiagnosticGroup | null>(null);
  return <TopologyDiagnosticsSection nodes={[]} edges={[]} openGroup={open} onOpenGroupChange={setOpen} onSetMapHighlight={() => {}} />;
}
createRoot(document.getElementById('root')!).render(<HotkeysProvider appHotkeys={shortcutActions} defaultOptions={hotkeyDefaults}><QueryClientProvider client={client}><TooltipProvider>
  {new URLSearchParams(location.search).has('confirmation') ? <Confirmation />
    : new URLSearchParams(location.search).has('diagnostics') ? <Diagnostics /> : <Preview />}
</TooltipProvider></QueryClientProvider></HotkeysProvider>);
