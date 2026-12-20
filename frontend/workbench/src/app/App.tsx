import { HotkeysProvider } from '@tanstack/react-hotkeys';
import { shortcutActions, hotkeyDefaults } from '@/domain/shortcuts';
import { lazy, Suspense } from 'react';
import { TooltipProvider } from '@/components/ui/tooltip';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { WorkbenchLifecycle } from '@/state/workbench/WorkbenchLifecycle';
import { LoadingFallback } from '@/features/layout/WorkspaceFooter';
import { ErrorBoundary } from './ErrorBoundary';
const GraphWorkspace = lazy(async () => ({ default: (await import('./GraphWorkspace')).GraphWorkspace }));
const FlightWorkspace = lazy(async () => ({ default: (await import('./FlightWorkspace')).FlightWorkspace }));

function WorkspaceEntry() {
  const state = useWorkbenchState();
  if (!state) return <LoadingFallback />;
  return <Suspense fallback={<LoadingFallback />}>
    {state.flight_mode ? <FlightWorkspace /> : <GraphWorkspace />}
  </Suspense>;
}
export function App() {
  return <ErrorBoundary><TooltipProvider delayDuration={300}>
    <HotkeysProvider appHotkeys={shortcutActions} defaultOptions={hotkeyDefaults}>
      <WorkbenchLifecycle><WorkspaceEntry /></WorkbenchLifecycle>
    </HotkeysProvider>
  </TooltipProvider></ErrorBoundary>;
}
