import { selectMapCategory } from '@/state/flights/useMapViewStore';
import { useRouteInspectionShortcuts } from './useRouteInspectionShortcuts';
import { useCallback, useEffect, useMemo, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { routeGeometryOptions, routeQueryKeys } from '@/api/routeQueries';
import { formatRouteOd } from '@/domain/features';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useMapLayerStore, useResolvedMapRoutes, type MapRouteMeta } from '@/state/map/useMapLayerStore';
import { showError } from '@/state/notifications/useStatusStore';
import type { useRouteLibraryController } from './useRouteLibraryController';

export function useRouteTableInspection(controller: ReturnType<typeof useRouteLibraryController>, openLayout: () => void) {
  const visible = useRouteTableInspectionStore(store => store.visible);
  const tableSource = useRouteTableInspectionStore(store => store.active);
  const source = tableSource ? 'table' : 'manual';
  const manual = useMapLayerStore(store => store.routesLayer);
  const currentRouteId = useRouteTableInspectionStore(store => store.currentRouteId);
  const showAllPage = useRouteTableInspectionStore(store => store.showAllPage);
  const visibility = useRouteTableInspectionStore(store => store.visibility);
  const client = useQueryClient();
  const { loadRoutesBatch } = useMapEntries();
  const rows = controller.displayRows;
  const ids = useMemo(() => tableSource ? rows.map(({ item }) => item.route_id)
    : [...manual.entries].sort((a, b) => a[1].slot - b[1].slot).map(([key]) => key), [tableSource, rows, manual.entries]);
  const loading = tableSource && controller.loading;
  const currentIndex = ids.indexOf(currentRouteId ?? '');
  const latest = useRef({ ids, loading });
  latest.current = { ids, loading };
  const single = useQuery({ ...routeGeometryOptions(currentRouteId ?? ''),
    enabled: !showAllPage && currentIndex >= 0 && !loading });
  const batch = useQuery({ queryKey: routeQueryKeys.inspectionPage(ids),
    enabled: showAllPage && ids.length > 0 && !loading,
    queryFn: async ({ signal }) => {
      const missing = ids.filter(id => !client.getQueryData(routeQueryKeys.geometry(id))
        || client.getQueryState(routeQueryKeys.geometry(id))?.isInvalidated);
      await loadRoutesBatch(missing.map(route_id => ({ route_id })), signal);
      return true;
    }, staleTime: 0 });
  const metadata = useMemo(() => {
    const base: Map<string, MapRouteMeta> = tableSource ? new Map(rows.map(({ item }, slot) => [item.route_id,
      { label: formatRouteOd(item), slot, visible: true }])) : manual.entries;
    return new Map([...base].map(([id, meta]) => [id, { ...meta, visible: visibility[id] ?? meta.visible }]));
  }, [tableSource, rows, manual.entries, visibility]);
  const entries = useResolvedMapRoutes(metadata);
  const visibleRoutes = useMemo(() => new Map([...entries].filter(([id, entry]) => visible && entry.visible && (showAllPage || id === currentRouteId))),
    [entries, visible, showAllPage, currentRouteId]);
  const focusRequest = useRouteTableInspectionStore(store => store.focusRequest);
  const fitVersion = useRouteTableInspectionStore(store => store.fitVersion);
  const focus = useCallback((key: string, reveal = true) => {
    if (reveal) {
      focused.current = key;
      selectMapCategory('routes');
      useRouteTableInspectionStore.setState({ visible: true });
    }
    useRouteTableInspectionStore.getState().focus(key);
  }, []);
  const focused = useRef<string | null>(null);
  useEffect(() => { focused.current = null; }, [source]);
  useEffect(() => {
    if (!currentRouteId || !entries.has(currentRouteId) || focused.current === currentRouteId) return;
    focused.current = currentRouteId;
    focus(currentRouteId, false);
  }, [currentRouteId, entries, focus]);
  useEffect(() => {
    if (!currentRouteId) return;
    const state = useRouteInspectionStore.getState();
    if (state.inspectedRouteId !== null && state.inspectedRouteId !== currentRouteId) routeInspectionActions.inspectFlights(currentRouteId);
    if (state.autoOverlayOnStep) routeInspectionActions.selectComparison(currentRouteId, null);
    else if (state.comparisonRouteId && state.comparisonRouteId !== currentRouteId) routeInspectionActions.clearComparison();
  }, [currentRouteId]);
  useEffect(() => {
    if (loading || ids.includes(currentRouteId ?? '')) return;
    const next = ids[0] ?? null;
    if (next === currentRouteId) return;
    useRouteTableInspectionStore.getState().select(next);
    if (showAllPage) useRouteTableInspectionStore.getState().showAll();
  }, [loading, ids, currentRouteId, showAllPage]);
  const error = showAllPage ? batch.error : single.error;
  useEffect(() => { if (error) showError(error.message); }, [error]);
  const start = useCallback((id?: string) => {
    selectMapCategory('routes');
    openLayout();
    useRouteTableInspectionStore.getState().start(id);
  }, [openLayout]);
  const select = useCallback((id: string) => {
    if (!latest.current.loading && latest.current.ids.includes(id)) useRouteTableInspectionStore.getState().select(id);
  }, []);
  const step = (delta: -1 | 1) => { const id = ids[currentIndex < 0 ? 0 : currentIndex + delta]; if (id) select(id); };
  const changePage = (delta: -1 | 1) => {
    const page = controller.page + delta;
    if (tableSource && !loading && page >= 1 && page <= (controller.data?.total_pages ?? 0)) controller.setPage(page);
  };
  useRouteInspectionShortcuts({ active: ids.length > 0, keys: ids, tableSource, loading, currentRouteId, showAllPage, select, focus, changePage,
    showAll: useRouteTableInspectionStore.getState().showAll, stop: useRouteTableInspectionStore.getState().showAll }, controller);
  const projection = useMemo(() => ({ visibleRoutes, entries, visible, focusRequest, fitVersion, source }), [entries, visibleRoutes, visible, focusRequest, fitVersion, source]);
  return { source, keys: ids, currentRouteId, currentIndex, showAllPage, rows, entries, projection, focus, start, select, step, changePage,
    showAll: useRouteTableInspectionStore.getState().showAll,
    stop: () => { selectMapCategory('routes'); useRouteTableInspectionStore.getState().stop(); openLayout(); },
    page: controller.data?.page ?? 0, totalPages: controller.data?.total_pages ?? 0, loading,
    review: controller.applyReview, savingReview: controller.savingReview,
    error, retry: () => void (showAllPage ? batch.refetch() : single.refetch()) };
}
export type RouteTableInspection = ReturnType<typeof useRouteTableInspection>;
