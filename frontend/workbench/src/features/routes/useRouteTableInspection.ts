import { inspectionMetadata, useInspectionNavigation } from '@/features/shared/useInspectionNavigation';
import { useInspectionGeometry } from '@/features/shared/useInspectionGeometry';
import { selectMapCategory } from '@/state/flights/useMapViewStore';
import { useHotkeys } from '@tanstack/react-hotkeys';
import { inspectionNavigation, taskNavigation, shortcut } from '@/features/shared/inspectionShortcuts';
import { useEffect, useMemo, useRef } from 'react';
import { routeGeometryOptions, routeQueryKeys } from '@/api/routeQueries';
import { formatRouteOd } from '@/domain/features';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useMapLayerStore, useResolvedMapRoutes, type MapRouteMeta } from '@/state/map/useMapLayerStore';
import type { useRouteLibraryController } from './useRouteLibraryController';

export function useRouteTableInspection(controller: ReturnType<typeof useRouteLibraryController>, openLayout: () => void, revealRoutes: (showMap?: boolean) => void) {
  const tableSource = useRouteTableInspectionStore(store => store.active);
  const visibility = useRouteTableInspectionStore(store => store.visibility);
  const manual = useMapLayerStore(store => store.routesLayer.entries);
  const { loadRoutesBatch, pinRoute } = useMapEntries();
  const rows = controller.displayRows;
  const metadata = useMemo(() => {
    const table = tableSource ? new Map<string, MapRouteMeta>(rows.map(({ item }, slot) => [item.route_id, {
      label: formatRouteOd(item), slot, visible: true,
    }])) : null;
    return inspectionMetadata(table, manual, visibility);
  }, [tableSource, rows, manual, visibility]);
  const entries = useResolvedMapRoutes(metadata);
  const navigation = useInspectionNavigation({
    useStore: useRouteTableInspectionStore, category: 'routes', metadata, entries, openLayout,
    loading: controller.loading, page: controller.page,
    totalPages: controller.data?.total_pages ?? 0, setPage: controller.setPage,
  });
  const geometry = useInspectionGeometry(navigation, routeQueryKeys, routeGeometryOptions,
    (missing, signal) => loadRoutesBatch(missing.map(route_id => ({ route_id })), signal));
  const { currentKey } = navigation;
  useEffect(() => {
    if (!currentKey) return;
    const state = useRouteInspectionStore.getState();
    if (state.inspectedRouteId !== null && state.inspectedRouteId !== currentKey) routeInspectionActions.inspectFlights(currentKey);
    if (state.autoOverlayOnStep) routeInspectionActions.selectComparison(currentKey, null);
    else if (state.comparisonRouteId && state.comparisonRouteId !== currentKey) routeInspectionActions.clearComparison();
  }, [currentKey]);
  const openSupport = (routeId: string, fromTable = false) => {
    selectMapCategory('routes');
    if (fromTable && !tableSource) useRouteTableInspectionStore.getState().start(routeId);
    else navigation.select(routeId);
    routeInspectionActions.inspectFlights(routeId);
    revealRoutes();
  };
  const locateSupportRoute = (routeId: string) => {
    revealRoutes(true);
    navigation.select(routeId);
    navigation.focus(routeId);
  };
  const inspected = useRouteInspectionStore(store => store.inspectedRouteId);
  const key = navigation.isolatedKey;
  const ready = !!key && !navigation.loading && (!inspected || inspected === key);
  const busy = useRef(false);
  type ReviewStatus = 'verified' | 'rejected';
  const currentRow = tableSource ? rows[navigation.currentIndex]?.item : undefined;
  const canReview = (id: string | null, status: ReviewStatus) => {
    if (!id || controller.savingReview || (id === key && !ready)) return false;
    const detail = entries.get(id)?.geometry.route;
    const row = currentRow?.route_id === id ? currentRow : undefined;
    // Manual routes and support flights must have a matching geometry of their own.
    const route = inspected === id ? detail : row ?? detail;
    return !!route?.matches_current_graph && route.status !== status
      && row?.matches_current_graph !== false && detail?.matches_current_graph !== false;
  };
  const scope = JSON.stringify([navigation.tableSource, navigation.tableSource && [controller.filters, controller.page, controller.pageSize, controller.sort]]);
  const latest = useRef({ scope, active: navigation.active, key, revision: 0 });
  if (latest.current.scope !== scope || latest.current.active !== navigation.active || latest.current.key !== key) {
    latest.current = { scope, active: navigation.active, key, revision: latest.current.revision + 1 };
  }
  const review = async (id: string | null, status: ReviewStatus, advance = false) => {
    if (!id || !canReview(id, status) || busy.current) return;
    busy.current = true;
    const next = advance ? navigation.keys[navigation.currentIndex + 1] : undefined;
    const revision = latest.current.revision;
    try {
      const saved = await controller.applyReview(id, status);
      const state = useRouteTableInspectionStore.getState();
      if (saved && next && state.currentKey === id && latest.current.revision === revision) state.select(next);
    } finally { busy.current = false; }
  };
  useHotkeys(navigation.active ? inspectionNavigation(navigation, openSupport) : [], { scope: 'routes-table' });
  useHotkeys(navigation.active ? [
    ...taskNavigation(navigation),
    shortcut('pin', () => { if (key) void pinRoute(key); }, ready && !manual.has(key ?? '')),
    shortcut('verify', () => void review(key, 'verified'), canReview(key, 'verified')),
    shortcut('reject', () => void review(key, 'rejected'), canReview(key, 'rejected')),
    shortcut('verifyNext', () => void review(key, 'verified', true), canReview(key, 'verified')),
    shortcut('rejectNext', () => void review(key, 'rejected', true), canReview(key, 'rejected')),
    shortcut('compare', () => {
      if (!key) return;
      routeInspectionActions.toggleTopComparison(key);
    }, ready),
  ] : [], { scope: 'routes' });
  return { ...navigation, ...geometry, openSupport, locateSupportRoute, rows, canReview, review };
}
export type RouteTableInspection = ReturnType<typeof useRouteTableInspection>;
