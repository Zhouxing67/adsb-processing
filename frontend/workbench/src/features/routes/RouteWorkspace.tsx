import { TableSubview } from '@/features/shared/TableSubview';
import { useCatalogueShortcuts } from '@/features/shared/useCatalogueShortcuts';
import { createContext, memo, useContext, useRef, type MutableRefObject, type ReactNode } from 'react';
import { useRouteLibraryController } from './useRouteLibraryController';
import { useRouteTableInspection, type RouteTableInspection } from './useRouteTableInspection';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { RouteFlightsPanel, type SupportPage } from './RouteFlightsPanel';
import { RouteLibraryPanel } from './RouteLibraryPanel';

const WorkspaceContext = createContext<{
  tableScroll: MutableRefObject<number>;
  memory: MutableRefObject<SupportPage | null>;
  splitView: boolean;
  controller: ReturnType<typeof useRouteLibraryController>; inspection: RouteTableInspection;
} | null>(null);
const ProjectionContext = createContext<RouteTableInspection['projection'] | undefined>(undefined);
export const useRouteMapProjection = () => useContext(ProjectionContext);
export const useRouteWorkspaceInspection = () => useContext(WorkspaceContext)?.inspection;

export function RouteWorkspaceProvider({ active, splitView, openLayout, revealRoutes, children }: {
  active: boolean; splitView: boolean; openLayout(): void; revealRoutes(showMap?: boolean): void; children: ReactNode;
}) {
  const tableScroll = useRef(0);
  const memory = useRef<SupportPage | null>(null);
  const controller = useRouteLibraryController(active, splitView);
  const inspection = useRouteTableInspection(controller, openLayout, revealRoutes);
  useCatalogueShortcuts('routes', controller, controller.data?.total_pages);
  return <WorkspaceContext.Provider value={{ controller, inspection, splitView, memory, tableScroll }}>
    <ProjectionContext.Provider value={inspection.projection}>{children}</ProjectionContext.Provider>
  </WorkspaceContext.Provider>;
}
export const WorkspaceRouteLibraryPanel = memo(function WorkspaceRouteLibraryPanel({ onOpenDetail, observation }: {
  onOpenDetail(flightKey: string): void;
  observation?: ReactNode;
}) {
  const routeId = useRouteInspectionStore(store => store.inspectedRouteId);
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error('RouteWorkspaceProvider required');
  const support = routeId && (
    <TableSubview detail={observation}>
      <RouteFlightsPanel routeId={routeId} inspection={workspace.inspection} memory={workspace.memory} splitView={workspace.splitView}
        onOpenDetail={onOpenDetail} onClose={() => routeInspectionActions.inspectFlights(null)} />
    </TableSubview>
  );
  return (
    <TableSubview detail={support}>
      <RouteLibraryPanel scrollTop={workspace.tableScroll} controller={workspace.controller} inspection={workspace.inspection} />
    </TableSubview>
  );
});
