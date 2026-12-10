import { selectMapCategory } from '@/state/map/useMapDisplayStore';
import { useFlightInspectionShortcuts } from './useFlightInspectionShortcuts';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import { useResolvedMapFlights, type MapFlightMeta } from '@/state/map/useMapLayerStore';
import type { FocusRequest } from '@/state/map/mapLayerCollection';
import { useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { showError } from '@/state/notifications/useStatusStore';
import { useMapEntries } from '@/features/map/useMapEntries';
import type { useFlightPanelController } from './useFlightPanelController';

export function useFlightInspection(controller: ReturnType<typeof useFlightPanelController>, openLayout: () => void) {
  const visible = useFlightInspectionStore(store => store.visible);
  const active = useFlightInspectionStore(store => store.active);
  const currentKey = useFlightInspectionStore(store => store.currentKey);
  const showAllPage = useFlightInspectionStore(store => store.showAllPage);
  const visibility = useFlightInspectionStore(store => store.visibility);
  const boxSelectActive = useStandAssignStore(store => store.boxSelectActive);
  const client = useQueryClient();
  const { loadFlightsBatch } = useMapEntries();
  const rows = controller.displayRows;
  const currentIndex = rows.findIndex(row => row.item.flight_key === currentKey);
  const latest = useRef({ rows });
  latest.current = { rows };
  const geometry = useQuery({ ...flightGeometryOptions(currentKey ?? ''),
    enabled: active && !showAllPage && currentIndex >= 0 && !controller.loading,
  });
  const keys = useMemo(() => rows.map(row => row.item.flight_key), [rows]);
  const batch = useQuery({
    queryKey: flightQueryKeys.inspectionPage(keys),
    enabled: active && showAllPage && keys.length > 0 && !controller.loading,
    queryFn: async ({ signal }) => {
      const missing = keys.filter(key => !client.getQueryData(flightQueryKeys.geometry(key))
        || client.getQueryState(flightQueryKeys.geometry(key))?.isInvalidated);
      await loadFlightsBatch(missing.map(flight_key => ({ flight_key })), signal);
      return true;
    },
    staleTime: 0,
  });
  const metadata = useMemo(() => new Map(rows.map(({ item }, slot): [string, MapFlightMeta] => [item.flight_key, {
    label: String(item.flight_number || item.flight_id), slot,
    trajectoryVisible: true, pathVisible: true, ...visibility[item.flight_key],
  }])), [rows, visibility]);
  const entries = useResolvedMapFlights(metadata);
  const visibleFlights = useMemo(() => !active ? undefined : !visible ? new Map<string, import('@/api/types').MapFlightEntry>() : showAllPage ? entries
    : new Map([...entries].filter(([key]) => key === currentKey)), [active, visible, showAllPage, entries, currentKey]);
  const [focusRequest, setFocusRequest] = useState<FocusRequest | null>(null);
  useEffect(() => { if (!active) setFocusRequest(null); }, [active]);
  const focused = useRef<string | null>(null);
  const focus = useCallback((key: string, reveal = true) => {
    if (reveal) {
      focused.current = key;
      selectMapCategory('flights');
      useFlightInspectionStore.setState({ visible: true });
    }
    if (useStandAssignStore.getState().active && useStandAssignStore.getState().viewLockedOnStand) return;
    setFocusRequest(previous => ({ key, seq: (previous?.seq ?? 0) + 1 }));
  }, []);
  useEffect(() => { if (!active) focused.current = null; }, [active]);
  useEffect(() => {
    if (!active) return;
    if (!currentKey || !entries.has(currentKey) || focused.current === currentKey) return;
    focused.current = currentKey;
    focus(currentKey, false);
  }, [active, currentKey, entries, focus]);
  useEffect(() => {
    if (!active || controller.loading) return;
    if (!rows.some(row => row.item.flight_key === currentKey)) {
      useFlightInspectionStore.getState().select(rows[0]?.item.flight_key ?? null);
      if (showAllPage) useFlightInspectionStore.getState().showAll();
    }
  }, [active, controller.loading, currentKey, rows, showAllPage]);
  useEffect(() => {
    if (active && boxSelectActive) useFlightInspectionStore.getState().showAll();
  }, [active, boxSelectActive]);
  const error = showAllPage ? batch.error : geometry.error;
  useEffect(() => { if (error && active) showError(error.message); }, [error, active]);
  const start = useCallback((key?: string) => {
    selectMapCategory('flights');
    useRouteTableInspectionStore.getState().stop();
    openLayout();
    useFlightInspectionStore.getState().start(key);
  }, [openLayout]);
  const select = useCallback((key: string) => {
    if (!latest.current.rows.some(row => row.item.flight_key === key)) return;
    useFlightInspectionStore.getState().select(key);
  }, []);
  const step = (delta: -1 | 1) => {
    if (controller.loading) return;
    const next = currentIndex < 0 ? 0 : currentIndex + delta;
    const key = rows[next]?.item.flight_key;
    if (key) select(key);
  };
  const changePage = (delta: -1 | 1) => {
    const target = controller.page + delta;
    if (controller.loading || target < 1 || target > (controller.catalogue?.total_pages ?? 0)) return;
    controller.setPage(target);
  };
  const editor = useFlightInspectionShortcuts({ active, currentKey, showAllPage, entries, select, focus, changePage,
    showAll: useFlightInspectionStore.getState().showAll, stop: useFlightInspectionStore.getState().stop,
    updateVisibility: useFlightInspectionStore.getState().updateVisibility }, controller);
  const projection = useMemo(() => active ? { visibleFlights: visibleFlights!, entries, visible, focusRequest } : undefined,
    [active, entries, visibleFlights, visible, focusRequest]);
  return { ...editor, captureRetained: controller.captureRetained, active, currentKey, currentIndex, rows, entries, showAllPage, projection, focus,
    showAll: useFlightInspectionStore.getState().showAll,
    loading: controller.loading, page: controller.catalogue?.page ?? 0,
    totalPages: controller.catalogue?.total_pages ?? 0,
    error, retry: () => void (showAllPage ? batch.refetch() : geometry.refetch()),
    start, select, step, changePage, stop: useFlightInspectionStore.getState().stop };
}
export type FlightInspection = ReturnType<typeof useFlightInspection>;
