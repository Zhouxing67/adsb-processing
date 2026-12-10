import { useTablePageShortcut } from '@/features/shared/useTablePageShortcut';
import { useTableSearchShortcut } from '@/features/shared/useTableSearchShortcut';
import { createContext, memo, useContext, type ReactNode } from 'react';
import { useRouteLibraryController } from './useRouteLibraryController';
import { useRouteTableInspection, type RouteTableInspection } from './useRouteTableInspection';
import { RouteLibraryPanel } from './RouteLibraryPanel';

const WorkspaceContext = createContext<{
  controller: ReturnType<typeof useRouteLibraryController>; inspection: RouteTableInspection;
} | null>(null);
const ProjectionContext = createContext<RouteTableInspection['projection'] | undefined>(undefined);
export const useRouteMapProjection = () => useContext(ProjectionContext);
export const useRouteWorkspaceInspection = () => useContext(WorkspaceContext)?.inspection;

export function RouteWorkspaceProvider({ active, splitView, openLayout, children }: {
  active: boolean; splitView: boolean; openLayout(): void; children: ReactNode;
}) {
  const controller = useRouteLibraryController(active, splitView);
  const inspection = useRouteTableInspection(controller, openLayout);
  useTableSearchShortcut('routes', active, inspection.source === 'table');
  useTablePageShortcut('routes', active, inspection.source === 'table', controller.canAppendPage, controller.appendPageToMap);
  return <WorkspaceContext.Provider value={{ controller, inspection }}>
    <ProjectionContext.Provider value={inspection.projection}>{children}</ProjectionContext.Provider>
  </WorkspaceContext.Provider>;
}
export const WorkspaceRouteLibraryPanel = memo(function WorkspaceRouteLibraryPanel() {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error('RouteWorkspaceProvider required');
  return <RouteLibraryPanel controller={workspace.controller} inspection={workspace.inspection} />;
});
