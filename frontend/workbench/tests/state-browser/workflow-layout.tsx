import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Button } from '../../src/components/ui/button';
import { useGraphWorkspaceLayout, useFlightWorkspaceLayout } from '../../src/app/useWorkspaceLayout';
import type { MainView } from '../../src/state/workbench/types';

function Graph() {
  const layout = useGraphWorkspaceLayout({ topologyOpen: false });
  return <><output data-testid="editing">{String(layout.graphEditing)}</output>
    <Button onClick={() => layout.setGraphEditing(value => !value)}>edit</Button></>;
}
function Flight() {
  const [currentView, onSelectView] = useState<MainView>('map');
  const layout = useFlightWorkspaceLayout({ topologyOpen: false, currentView, onSelectView });
  return <><output data-testid="view">{currentView}</output>
    <output data-testid="split">{JSON.stringify(layout.splitViews)}</output>
    <output data-testid="width">{layout.splitLeftSize}</output>
    <Button onClick={layout.openFlightInspection}>flights</Button>
    <Button onClick={layout.openRouteInspection}>routes</Button>
    <Button onClick={layout.revealFlightFromMap}>pick point</Button>
    <Button onClick={layout.restoreMapLayout}>back</Button>
    <Button onClick={() => layout.handleSplitLayoutChange({ left: 65 })}>resize</Button></>;
}
createRoot(document.getElementById('root')!).render(new URLSearchParams(location.search).has('flight') ? <Flight /> : <Graph />);
