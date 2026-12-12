import { formatFlightLabel } from '@/domain/features';
import { selectMapCategory } from '@/state/flights/useMapViewStore';
import { useFlightInspectionShortcuts } from './useFlightInspectionShortcuts';
import { useCallback, useEffect, useMemo, useRef } from 'react';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import { useMapLayerStore, useResolvedMapFlights, type MapFlightMeta } from '@/state/map/useMapLayerStore';
import { useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { showError } from '@/state/notifications/useStatusStore';
import { useMapEntries } from '@/features/map/useMapEntries';
import type { useFlightPanelController } from './useFlightPanelController';

export function useFlightInspection(controller: ReturnType<typeof useFlightPanelController>, openLayout: () => void) {
  const visible = useFlightInspectionStore(store => store.visible);
  const tableSource = useFlightInspectionStore(store => store.active);
  const source = tableSource ? 'table' : 'manual';
  const manual = useMapLayerStore(store => store.flightsLayer);
  const currentKey = useFlightInspectionStore(store => store.currentKey);
  const showAllPage = useFlightInspectionStore(store => store.showAllPage);
  const visibility = useFlightInspectionStore(store => store.visibility);
  const boxSelectActive = useStandAssignStore(store => store.boxSelectActive);
  const client = useQueryClient();
  const { loadFlightsBatch } = useMapEntries();
  const rows = controller.displayRows;
  const keys = useMemo(() => tableSource ? rows.map(row => row.item.flight_key)
    : [...manual.entries].sort((a, b) => a[1].slot - b[1].slot).map(([key]) => key), [tableSource, rows, manual.entries]);
  const currentIndex = keys.indexOf(currentKey ?? '');
  const loading = tableSource && controller.loading;
  const latest = useRef({ keys });
  latest.current = { keys };
  const geometry = useQuery({ ...flightGeometryOptions(currentKey ?? ''),
    enabled: !showAllPage && currentIndex >= 0 && !loading,
  });
  const batch = useQuery({
    queryKey: flightQueryKeys.inspectionPage(keys),
    enabled: showAllPage && keys.length > 0 && !loading,
    queryFn: async ({ signal }) => {
      const missing = keys.filter(key => !client.getQueryData(flightQueryKeys.geometry(key))
        || client.getQueryState(flightQueryKeys.geometry(key))?.isInvalidated);
      await loadFlightsBatch(missing.map(flight_key => ({ flight_key })), signal);
      return true;
    },
    staleTime: 0,
  });
  const metadata = useMemo(() => {
    const base: Map<string, MapFlightMeta> = tableSource ? new Map(rows.map(({ item }, slot) => [item.flight_key, {
      label: formatFlightLabel(item), slot, trajectoryVisible: true, pathVisible: true,
    }])) : manual.entries;
    return new Map([...base].map(([key, meta]) => [key, { ...meta, ...visibility[key] }]));
  }, [tableSource, rows, manual.entries, visibility]);
  const entries = useResolvedMapFlights(metadata);
  const visibleFlights = useMemo(() => new Map([...entries].filter(([key]) => visible && (showAllPage || key === currentKey))),
    [entries, visible, showAllPage, currentKey]);
  const focusRequest = useFlightInspectionStore(store => store.focusRequest);
  const fitVersion = useFlightInspectionStore(store => store.fitVersion);
  const focused = useRef<string | null>(null);
  const focus = useCallback((key: string, reveal = true) => {
    if (reveal) {
      focused.current = key;
      selectMapCategory('flights');
      useFlightInspectionStore.setState({ visible: true });
    }
    if (useStandAssignStore.getState().active && useStandAssignStore.getState().viewLockedOnStand) return;
    useFlightInspectionStore.getState().focus(key);
  }, []);
  useEffect(() => { focused.current = null; }, [source]);
  useEffect(() => {
    if (!currentKey || !entries.has(currentKey) || focused.current === currentKey) return;
    focused.current = currentKey;
    focus(currentKey, false);
  }, [currentKey, entries, focus]);
  useEffect(() => {
    if (loading) return;
    if (!keys.includes(currentKey ?? '')) {
      const next = keys[0] ?? null;
      if (next === currentKey) return;
      useFlightInspectionStore.getState().select(next);
      if (showAllPage) useFlightInspectionStore.getState().showAll();
    }
  }, [loading, currentKey, keys, showAllPage]);
  useEffect(() => {
    if (boxSelectActive) useFlightInspectionStore.getState().showAll();
  }, [boxSelectActive]);
  const error = showAllPage ? batch.error : geometry.error;
  useEffect(() => { if (error) showError(error.message); }, [error]);
  const start = useCallback((key?: string) => {
    selectMapCategory('flights');
    openLayout();
    useFlightInspectionStore.getState().start(key);
  }, [openLayout]);
  const select = useCallback((key: string) => {
    if (!latest.current.keys.includes(key)) return;
    useFlightInspectionStore.getState().select(key);
  }, []);
  const step = (delta: -1 | 1) => {
    if (loading) return;
    const next = currentIndex < 0 ? 0 : currentIndex + delta;
    const key = keys[next];
    if (key) select(key);
  };
  const changePage = (delta: -1 | 1) => {
    const target = controller.page + delta;
    if (!tableSource || loading || target < 1 || target > (controller.catalogue?.total_pages ?? 0)) return;
    controller.setPage(target);
  };
  const editor = useFlightInspectionShortcuts({ active: keys.length > 0, keys, tableSource, loading, currentKey, showAllPage, entries, select, focus, changePage,
    showAll: useFlightInspectionStore.getState().showAll, stop: useFlightInspectionStore.getState().showAll,
    updateVisibility: useFlightInspectionStore.getState().updateVisibility }, controller);
  const projection = useMemo(() => ({ visibleFlights, entries, visible, focusRequest, fitVersion, source }),
    [entries, visibleFlights, visible, focusRequest, fitVersion, source]);
  return { ...editor, match: controller.handleRetryMatchRow, source, keys, currentKey, currentIndex, rows, entries, showAllPage, projection, focus,
    showAll: useFlightInspectionStore.getState().showAll,
    loading, page: controller.catalogue?.page ?? 0,
    totalPages: controller.catalogue?.total_pages ?? 0,
    error, retry: () => void (showAllPage ? batch.refetch() : geometry.refetch()),
    start, select, step, changePage, stop: () => { selectMapCategory('flights'); useFlightInspectionStore.getState().stop(); openLayout(); } };

}
export type FlightInspection = ReturnType<typeof useFlightInspection>;
