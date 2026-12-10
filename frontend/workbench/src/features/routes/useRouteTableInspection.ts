import { selectMapCategory } from '@/state/map/useMapDisplayStore';
import { useRouteInspectionShortcuts } from './useRouteInspectionShortcuts';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { routeGeometryOptions, routeQueryKeys } from '@/api/routeQueries';
import { formatRouteOd } from '@/domain/features';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useResolvedMapRoutes, type MapRouteMeta } from '@/state/map/useMapLayerStore';
import type { FocusRequest } from '@/state/map/mapLayerCollection';
import { showError } from '@/state/notifications/useStatusStore';
import type { useRouteLibraryController } from './useRouteLibraryController';

export function useRouteTableInspection(controller: ReturnType<typeof useRouteLibraryController>, openLayout: () => void) {
  const visible = useRouteTableInspectionStore(store => store.visible);
  const active = useRouteTableInspectionStore(store => store.active);
  const currentRouteId = useRouteTableInspectionStore(store => store.currentRouteId);
  const showAllPage = useRouteTableInspectionStore(store => store.showAllPage);
  const visibility = useRouteTableInspectionStore(store => store.visibility);
  const client = useQueryClient();
  const { loadRoutesBatch } = useMapEntries();
  const rows = controller.displayRows;
  const ids = useMemo(() => rows.map(({ item }) => item.route_id), [rows]);
  const currentIndex = ids.indexOf(currentRouteId ?? '');
  const latest = useRef({ rows, loading: controller.loading });
  latest.current = { rows, loading: controller.loading };
  const single = useQuery({ ...routeGeometryOptions(currentRouteId ?? ''),
    enabled: active && !showAllPage && currentIndex >= 0 && !controller.loading });
  const batch = useQuery({ queryKey: routeQueryKeys.inspectionPage(ids),
    enabled: active && showAllPage && ids.length > 0 && !controller.loading,
    queryFn: async ({ signal }) => {
      const missing = ids.filter(id => !client.getQueryData(routeQueryKeys.geometry(id))
        || client.getQueryState(routeQueryKeys.geometry(id))?.isInvalidated);
      await loadRoutesBatch(missing.map(route_id => ({ route_id })), signal);
      return true;
    }, staleTime: 0 });
  const metadata = useMemo(() => new Map(rows.map(({ item }, slot): [string, MapRouteMeta] => [item.route_id,
    { label: formatRouteOd(item), slot, visible: visibility[item.route_id] ?? true }])), [rows, visibility]);
  const entries = useResolvedMapRoutes(metadata);
  const visibleRoutes = useMemo(() => new Map([...entries].filter(([id, entry]) => visible && entry.visible && (showAllPage || id === currentRouteId))),
    [entries, visible, showAllPage, currentRouteId]);
  const [focusRequest, setFocusRequest] = useState<FocusRequest | null>(null);
  const focus = useCallback((key: string, reveal = true) => {
    if (reveal) {
      focused.current = key;
      selectMapCategory('routes');
      useRouteTableInspectionStore.setState({ visible: true });
    }
    setFocusRequest(previous => ({ key, seq: (previous?.seq ?? 0) + 1 }));
  }, []);
  useEffect(() => { if (!active) setFocusRequest(null); }, [active]);
  const focused = useRef<string | null>(null);
  useEffect(() => { if (!active) focused.current = null; }, [active]);
  useEffect(() => {
    if (!active || !currentRouteId || !entries.has(currentRouteId) || focused.current === currentRouteId) return;
    focused.current = currentRouteId;
    focus(currentRouteId, false);
  }, [active, currentRouteId, entries, focus]);
  useEffect(() => {
    if (!active) return;
    const { inspectedRouteId, comparisonRouteId, comparisonFlightKeys, selectedComparisonKey } = useRouteInspectionStore.getState();
    return () => useRouteInspectionStore.setState({ inspectedRouteId, comparisonRouteId, comparisonFlightKeys, selectedComparisonKey });
  }, [active]);
  useEffect(() => {
    if (!active || !currentRouteId) return;
    const state = useRouteInspectionStore.getState();
    if (state.inspectedRouteId !== null && state.inspectedRouteId !== currentRouteId) routeInspectionActions.inspectFlights(currentRouteId);
    if (state.autoOverlayOnStep) routeInspectionActions.selectComparison(currentRouteId, null);
    else if (state.comparisonRouteId && state.comparisonRouteId !== currentRouteId) routeInspectionActions.clearComparison();
  }, [active, currentRouteId]);
  useEffect(() => {
    if (!active || controller.loading || ids.includes(currentRouteId ?? '')) return;
    const next = ids[0] ?? null;
    if (next === currentRouteId) return;
    useRouteTableInspectionStore.getState().select(next);
    if (showAllPage) useRouteTableInspectionStore.getState().showAll();
  }, [active, controller.loading, ids, currentRouteId, showAllPage]);
  const error = showAllPage ? batch.error : single.error;
  useEffect(() => { if (active && error) showError(error.message); }, [active, error]);
  const start = useCallback((id?: string) => {
    selectMapCategory('routes');
    useFlightInspectionStore.getState().stop();
    openLayout();
    useRouteTableInspectionStore.getState().start(id);
  }, [openLayout]);
  const select = useCallback((id: string) => {
    if (!latest.current.loading && latest.current.rows.some(({ item }) => item.route_id === id)) useRouteTableInspectionStore.getState().select(id);
  }, []);
  const step = (delta: -1 | 1) => { const id = ids[currentIndex < 0 ? 0 : currentIndex + delta]; if (id) select(id); };
  const changePage = (delta: -1 | 1) => {
    const page = controller.page + delta;
    if (!controller.loading && page >= 1 && page <= (controller.data?.total_pages ?? 0)) controller.setPage(page);
  };
  useRouteInspectionShortcuts({ active, currentRouteId, showAllPage, select, focus, changePage,
    showAll: useRouteTableInspectionStore.getState().showAll, stop: useRouteTableInspectionStore.getState().stop }, controller);
  const projection = useMemo(() => active ? { visibleRoutes, entries, visible, focusRequest } : undefined, [active, entries, visibleRoutes, visible, focusRequest]);
  return { active, currentRouteId, currentIndex, showAllPage, rows, entries, projection, focus, start, select, step, changePage,
    showAll: useRouteTableInspectionStore.getState().showAll, stop: useRouteTableInspectionStore.getState().stop,
    page: controller.data?.page ?? 0, totalPages: controller.data?.total_pages ?? 0, loading: controller.loading,
    review: controller.applyReview, savingReview: controller.savingReview,
    error, retry: () => void (showAllPage ? batch.refetch() : single.refetch()) };
}
export type RouteTableInspection = ReturnType<typeof useRouteTableInspection>;
