import { useTablePageShortcut } from '@/features/shared/useTablePageShortcut';
import { RailFlightRunwayPopover } from './RunwayEditor';
import { RailFlightStandPopover } from './RailFlightStandPopover';
import { useTableSearchShortcut } from '@/features/shared/useTableSearchShortcut';
import { createContext, memo, useContext, type ComponentProps, type ReactNode } from 'react';
import { useFlightPanelController } from './useFlightPanelController';
import { useFlightInspection, type FlightInspection } from './useFlightInspection';
import { FlightPanel } from './FlightPanel';
import { MapSelectionRail } from './MapSelectionRail';

const FlightWorkspaceContext = createContext<{
  controller: ReturnType<typeof useFlightPanelController>; inspection: FlightInspection;
} | null>(null);
const ProjectionContext = createContext<FlightInspection['projection'] | undefined>(undefined);
export const useFlightMapProjection = () => useContext(ProjectionContext);

/** Own table interactions below Workspace, so filter drafts and dialogs cannot render the map shell. */
export function FlightWorkspaceProvider({ children, openLayout, runwayOptions, ...options }:
  Parameters<typeof useFlightPanelController>[0] & { runwayOptions?: string[]; openLayout(): void; children: ReactNode }) {
  const controller = useFlightPanelController(options);
  const inspection = useFlightInspection(controller, openLayout);
  useTableSearchShortcut('flights', options.active, inspection.source === 'table');
  useTablePageShortcut('flights', options.active, inspection.source === 'table', controller.canAppendPage, controller.appendPageToMap);
  const { editor } = inspection;
  const editorProps = editor && {
    flightKey: editor.key,
    label: String(inspection.entries.get(editor.key)?.label || editor.key),
    defaultOpen: true,
    onRestoreFocus: inspection.restoreEditorFocus,
    onOpenChange: (open: boolean) => { if (!open) inspection.closeEditor(); },
  };
  return <FlightWorkspaceContext.Provider value={{ controller, inspection }}>
    <ProjectionContext.Provider value={inspection.projection}>
      {children}
      {editor && editorProps && <div key={editor.key} className="fixed left-1/2 top-20 z-[2100]">
        {editor.field === 'runway'
          ? <RailFlightRunwayPopover {...editorProps} runwayOptions={runwayOptions ?? controller.catalogue?.graph_runway_options ?? []} />
          : <RailFlightStandPopover {...editorProps} standOptions={controller.catalogue?.graph_stand_options ?? []} />}
      </div>}
    </ProjectionContext.Provider>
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
