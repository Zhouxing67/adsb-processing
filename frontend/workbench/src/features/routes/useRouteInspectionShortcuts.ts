import { useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { useMapViewStore } from '@/state/flights/useMapViewStore';
import { useRef } from 'react';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { inspectionNavigation, shortcut } from '@/features/shared/inspectionShortcuts';
import { useMapEntries } from '@/features/map/useMapEntries';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { showError } from '@/state/notifications/useStatusStore';
import type { useRouteLibraryController } from './useRouteLibraryController';

interface Queue {
  keys: string[]; tableSource: boolean; loading: boolean; active: boolean; currentRouteId: string | null; showAllPage: boolean;
  select(key: string): void; focus(key: string): void; showAll(): void; stop(): void; changePage(delta: -1 | 1): void;
}
export function useRouteInspectionShortcuts(queue: Queue, controller: ReturnType<typeof useRouteLibraryController>) {
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const { loadRoute } = useMapEntries();
  const busy = useRef(false);
  const keys = queue.keys;
  const category = useMapViewStore(store => store.category);
  const key = queue.showAllPage ? null : queue.currentRouteId;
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
      if (saved && advance && next && state.currentRouteId === key && latest.current.revision === revision) state.select(next);
    } finally { busy.current = false; }
  };
  const pin = async () => {
    if (!key || useMapLayerStore.getState().routesLayer.entries.has(key)) return;
    try {
      const value = await loadRoute({ route_id: key });
      if (!useMapLayerStore.getState().routesLayer.entries.has(key)) mapActions.setRoute({ routeId: key, value });
    } catch (error) { showError(error instanceof Error ? error.message : '路径加载失败'); }
  };
  useKeyboardShortcuts([
    ...inspectionNavigation({ ...queue, keys, currentKey: key, loading: queue.loading,
      page: queue.tableSource ? controller.data?.page : 0, totalPages: queue.tableSource ? controller.data?.total_pages : 0 }),
    shortcut('pin', () => void pin(), ready && !useMapLayerStore.getState().routesLayer.entries.has(key ?? '')),
    shortcut('verify', () => void review('verified', false), ready && !controller.savingReview),
    shortcut('reject', () => void review('rejected', false), ready && !controller.savingReview),
    shortcut('verifyNext', () => void review('verified', true), ready && !controller.savingReview),
    shortcut('rejectNext', () => void review('rejected', true), ready && !controller.savingReview),
    shortcut('compare', () => {
      if (!key) return;
      routeInspectionActions.toggleTopComparison(key);
    }, ready),
    shortcut('related', () => { if (key) routeInspectionActions.inspectFlights(useRouteInspectionStore.getState().inspectedRouteId === key ? null : key); }, ready),
  ], { scope: 'inspection', contexts: ['routes', ...(category === 'routes' ? ['map'] : [])], enabled: queue.active && !topologyOpen });
}
