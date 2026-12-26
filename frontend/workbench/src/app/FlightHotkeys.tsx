import { useStemMode } from '@/state/routes/useStemMode';
import { flightScopes } from '@/domain/shortcuts';
import { getHotkeyManager } from '@tanstack/react-hotkeys';
import { useLayoutEffect, useState } from 'react';
import { useMapViewStore } from '@/state/flights/useMapViewStore';
import { useObservationStore } from '@/state/map/useObservationStore';
import { useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';

// Split panes stay mounted. Only the focused pane contributes a task and local commands.
export function FlightHotkeys({ view, flightCatalogue, routeCatalogue }: { view: string; flightCatalogue: boolean; routeCatalogue: boolean }) {
  const stems = useStemMode(state => state.active);
  const [pane, setPane] = useState(view);
  const category = useMapViewStore(state => state.category);
  const support = useObservationStore(state => !!state.supportKey);
  const topology = useSurfaceBrowseStore(state => state.topologyOpen);
  const editing = useObservationStore(state => state.busy || state.targetIndex !== null);
  useLayoutEffect(() => setPane(view), [view]);
  useLayoutEffect(() => {
    function focus(event: Event) {
      if (!(event.target instanceof Element)) return;
      const context = event.target.closest<HTMLElement>('[data-shortcut-context]')?.dataset.shortcutContext;
      if (context) setPane(context);
    }
    window.addEventListener('focusin', focus, true);
    window.addEventListener('pointerdown', focus, true);
    return () => {
      window.removeEventListener('focusin', focus, true);
      window.removeEventListener('pointerdown', focus, true);
    };
  }, []);
  useLayoutEffect(() => {
    if (topology) return;
    const manager = getHotkeyManager();
    const catalogue = category === 'flights' ? flightCatalogue : routeCatalogue;
    const task = stems && pane === 'routes' ? 'stems' : !stems && pane === 'stems' ? 'routes' : pane;
    const scopes = flightScopes(task, category, support, editing, catalogue)
      .filter(scope => !stems || !scope.startsWith('routes'));
    if (stems && pane === 'map' && category === 'routes' && !editing) scopes.push('stems');
    const release = scopes.map(scope => manager.activateScope(scope));
    return () => release.forEach(dispose => dispose());
  }, [pane, category, support, topology, editing, flightCatalogue, routeCatalogue, stems]);
  return null;
}
