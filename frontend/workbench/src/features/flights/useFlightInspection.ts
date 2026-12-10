import { useCallback, useEffect, useRef } from 'react';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useQuery } from '@tanstack/react-query';
import { flightGeometryOptions } from '@/api/flightQueries';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { showError } from '@/state/notifications/useStatusStore';
import type { useFlightPanelController } from './useFlightPanelController';

export function useFlightInspection(controller: ReturnType<typeof useFlightPanelController>, openLayout: () => void) {
  const active = useFlightInspectionStore(store => store.active);
  const currentKey = useFlightInspectionStore(store => store.currentKey);
  const scope = JSON.stringify([controller.catalogue?.graph_id, controller.filters, controller.sort, controller.page, controller.pageSize]);
  const rows = controller.displayRows;
  const currentIndex = rows.findIndex(row => row.item.flight_key === currentKey);
  const latest = useRef({ rows });
  latest.current = { rows };
  const geometry = useQuery({ ...flightGeometryOptions(currentKey ?? ''),
    enabled: active && currentIndex >= 0 && !controller.loading,
  });
  useEffect(() => {
    if (!active || controller.loading) return;
    if (!rows.some(row => row.item.flight_key === currentKey)) {
      useFlightInspectionStore.getState().select(rows[0]?.item.flight_key ?? null);
    }
  }, [active, controller.loading, currentKey, rows]);
  useEffect(() => {
    if (!active || !currentKey || !geometry.data || controller.loading) return;
    const row = latest.current.rows.find(row => row.item.flight_key === currentKey);
    if (!row) return;
    const existing = useMapLayerStore.getState().flightsLayer.entries.get(currentKey);
    mapActions.setFlight({ key: currentKey, value: {
      ...existing, label: String(row.item.flight_number || row.item.flight_id),
      trajectoryVisible: true, pathVisible: existing?.pathVisible ?? true,
    } });
    mapActions.isolateFlight({ key: currentKey });
    mapActions.focusFlight({ key: currentKey, preserveView: true });
  }, [active, currentKey, controller.loading, geometry.data, scope]);
  useEffect(() => { if (geometry.error && active) showError(geometry.error.message); }, [geometry.error, active]);
  const start = useCallback((key?: string) => {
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
  return { active, currentKey, currentIndex, rows, loading: controller.loading,
    page: controller.catalogue?.page ?? 0, totalPages: controller.catalogue?.total_pages ?? 0,
    error: geometry.error, retry: () => void geometry.refetch(),
    start, select, step, changePage, stop: useFlightInspectionStore.getState().stop };
}
export type FlightInspection = ReturnType<typeof useFlightInspection>;
