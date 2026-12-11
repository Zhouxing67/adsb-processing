import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TooltipProvider } from '@/components/ui/tooltip';
import { StandEditorCell } from '@/features/flights/StandEditorCell';
import { StandClusterPanel } from '@/features/surface/StandClusterPanel';
import { SurfaceEditingContext } from '@/features/surface/SurfaceEditing';
import type { SurfaceEditing } from '@/features/surface/SurfaceEditing';
import { RouteNoteCell } from '@/features/routes/RouteReviewCells';
import type { FlightItem, RouteItem, StandCluster } from '@/api/types';
import '@/styles/index.css';

function Harness() {
  const [renames, setRenames] = useState(0);
  const [notes, setNotes] = useState(0);
  const editing: SurfaceEditing = { busy: false, runGraphCommand: async () => { setRenames(count => count + 1); return null; } };
  return <>
    <StandEditorCell item={{ flight_key: 'F1', flight_id: 'F1', stand_position: '009' } as FlightItem}
      standOptions={['009', '010']} onSave={async () => {}} />
    <RouteNoteCell item={{ route_id: 'R1', status: 'candidate', note: '原备注' } as RouteItem}
      saving={false} onSave={async () => { setNotes(count => count + 1); return true; }} />
    <div style={{ width: 400 }}><SurfaceEditingContext.Provider value={editing}>
      <StandClusterPanel clusters={[{ c_id: 1, name: '原名称', stands: ['009'], stand_refs: ['009'] } as StandCluster]}
        totalParkingEdges={1} clusteredParkingEdges={1} canEdit />
    </SurfaceEditingContext.Provider></div>
    <output data-testid="renames">{renames}</output><output data-testid="notes">{notes}</output>
  </>;
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
  <TooltipProvider><Harness /></TooltipProvider>
</QueryClientProvider>);
