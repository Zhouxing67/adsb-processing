import type { InspectionNavigation } from '@/features/shared/useInspectionNavigation';
import { useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { useMapViewStore } from '@/state/flights/useMapViewStore';
import { useRef } from 'react';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { inspectionNavigation, shortcut } from '@/features/shared/inspectionShortcuts';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import type { useRouteLibraryController } from './useRouteLibraryController';

export function useRouteInspectionShortcuts(queue: InspectionNavigation, controller: ReturnType<typeof useRouteLibraryController>, openSupport: (id: string) => void) {
  const supportOpen = useRouteInspectionStore(store => store.inspectedRouteId !== null);
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const { pinRoute } = useMapEntries();
  const busy = useRef(false);
  const keys = queue.keys;
  const category = useMapViewStore(store => store.category);
  const key = queue.isolatedKey;
  const ready = Boolean(key) && !queue.loading;
  const scope = JSON.stringify([queue.tableSource, queue.tableSource && [controller.filters, controller.page, controller.pageSize, controller.sort]]);
  const latest = useRef({ scope, active: queue.active, key, revision: 0 });
  if (latest.current.scope !== scope || latest.current.active !== queue.active || latest.current.key !== key) {
    latest.current = { scope, active: queue.active, key, revision: latest.current.revision + 1 };
  }
  const review = async (status: 'verified' | 'rejected', advance: boolean) => {
    if (!key || busy.current) return;
    busy.current = true;
    const next = keys[keys.indexOf(key) + 1];
    const revision = latest.current.revision;
    try {
      const saved = await controller.applyReview(key, status);
      const state = useRouteTableInspectionStore.getState();
      if (saved && advance && next && state.currentKey === key && latest.current.revision === revision) state.select(next);
    } finally { busy.current = false; }
  };
  useKeyboardShortcuts([
    ...inspectionNavigation(queue),
    shortcut('pin', () => { if (key) void pinRoute(key); }, ready && !useMapLayerStore.getState().routesLayer.entries.has(key ?? '')),
    shortcut('verify', () => void review('verified', false), ready && !controller.savingReview),
    shortcut('reject', () => void review('rejected', false), ready && !controller.savingReview),
    shortcut('verifyNext', () => void review('verified', true), ready && !controller.savingReview),
    shortcut('rejectNext', () => void review('rejected', true), ready && !controller.savingReview),
    shortcut('compare', () => {
      if (!key) return;
      routeInspectionActions.toggleTopComparison(key);
    }, ready),
    shortcut('related', () => {
      if (supportOpen) routeInspectionActions.inspectFlights(null);
      else if (key) openSupport(key);
    }, ready || supportOpen),
  ], { scope: 'inspection', contexts: [...(supportOpen ? [] : ['routes']), ...(category === 'routes' ? ['map'] : [])], enabled: queue.active && !topologyOpen });
  return (status: 'verified' | 'rejected') => review(status, true);
}
