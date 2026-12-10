import { createContext, memo, useContext, type ComponentProps, type ReactNode } from 'react';
import { useFlightPanelController } from './useFlightPanelController';
import { useFlightInspection, type FlightInspection } from './useFlightInspection';
import { FlightPanel } from './FlightPanel';
import { MapSelectionRail } from './MapSelectionRail';

const FlightWorkspaceContext = createContext<{
  controller: ReturnType<typeof useFlightPanelController>; inspection: FlightInspection;
} | null>(null);
const ProjectionContext = createContext<FlightInspection['projection']>(undefined);
export const useFlightMapProjection = () => useContext(ProjectionContext);

/** Own table interactions below Workspace, so filter drafts and dialogs cannot render the map shell. */
export function FlightWorkspaceProvider({ children, openLayout, ...options }:
  Parameters<typeof useFlightPanelController>[0] & { openLayout(): void; children: ReactNode }) {
  const controller = useFlightPanelController(options);
  const inspection = useFlightInspection(controller, openLayout);
  return <FlightWorkspaceContext.Provider value={{ controller, inspection }}>
    <ProjectionContext.Provider value={inspection.projection}>{children}</ProjectionContext.Provider>
  </FlightWorkspaceContext.Provider>;
}
function useFlightWorkspace() {
  const workspace = useContext(FlightWorkspaceContext);
  if (!workspace) throw new Error('FlightWorkspaceProvider required');
  return workspace;
}
export const WorkspaceFlightPanel = memo(function WorkspaceFlightPanel(props: Omit<ComponentProps<typeof FlightPanel>, 'controller' | 'inspection'>) {
  const { controller, inspection } = useFlightWorkspace();
  return <FlightPanel {...props} controller={controller} inspection={inspection} />;
});
export const WorkspaceMapSelectionRail = memo(function WorkspaceMapSelectionRail(props: Omit<ComponentProps<typeof MapSelectionRail>, 'flightInspection'>) {
  const { inspection } = useFlightWorkspace();
  return <MapSelectionRail {...props} flightInspection={inspection} />;
});
