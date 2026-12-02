import { api } from '@/api/client';
import type { FlightItem } from '@/api/types';
import { isAborted, loadFlightEntry } from '@/features/map/mapEntries';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import type { RouteComparisonInput } from '@/state/routes/useRouteInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';
import { routeQueryKeys } from './routeQueries';

export const ROUTE_COMPARISON_LIMIT = 5;

/** Loads and toggles comparison flight trajectories owned exclusively by route inspection. */
export function useRouteComparisonOverlay() {
  const queryClient = useQueryClient();
  const [loadingRouteId, setLoadingRouteId] = useState<string | null>(null);
  const [busyFlightKey, setBusyFlightKey] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const requestSeqRef = useRef(0);

  const cancel = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setLoadingRouteId(null);
  }, []);

  useEffect(() => cancel, [cancel]);

  const overlayTopFlights = useCallback(
    async (routeId: string, options?: { items?: FlightItem[]; silentIfEmpty?: boolean }) => {
      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;
      const seq = ++requestSeqRef.current;
      setLoadingRouteId(routeId);

      try {
        let items = options?.items;
        if (!items) {
          const data = await queryClient.fetchQuery({
            queryKey: routeQueryKeys.flights(routeId),
            queryFn: ({ signal }) => api.routeFlights(routeId, 50, signal),
          });
          if (controller.signal.aborted || seq !== requestSeqRef.current) return;
          items = data.items;
        }

        const sample = items.slice(0, ROUTE_COMPARISON_LIMIT);
        if (sample.length === 0) {
          if (!options?.silentIfEmpty) showStatus('该路径暂无支撑航班轨迹可叠加');
          return;
        }

        const loaded = await Promise.all(
          sample.map(async (item): Promise<RouteComparisonInput | null> => {
            try {
              const entry = await loadFlightEntry(
                queryClient,
                { flight_key: item.flight_key, label: item.flight_id, pathVisible: false },
                controller.signal,
              );
              return {
                flightKey: item.flight_key,
                label: String(item.flight_number || item.flight_id),
                geometry: entry.geometry,
              };
            } catch (failure) {
              if (isAborted(failure)) throw failure;
              return null;
            }
          }),
        );

        if (controller.signal.aborted || seq !== requestSeqRef.current) return;
        const valid = loaded.filter((item): item is RouteComparisonInput => item !== null);
        if (valid.length === 0) {
          showError('比对轨迹加载失败');
          return;
        }
        routeInspectionActions.setComparisonTrajectories({ routeId, entries: valid });
        showStatus(`已叠加 ${valid.length} 条路径比对轨迹`);
      } catch (failure) {
        if (!isAborted(failure) && seq === requestSeqRef.current) {
          showError(failure instanceof Error ? failure.message : '叠加比对轨迹失败');
        }
      } finally {
        if (seq === requestSeqRef.current) {
          setLoadingRouteId(null);
        }
      }
    },
    [queryClient],
  );

  const toggleTopFlights = useCallback(
    async (routeId: string, options?: { items?: FlightItem[] }) => {
      const { comparisonRouteId, comparisonTrajectories } = useRouteInspectionStore.getState();
      if (comparisonRouteId === routeId && comparisonTrajectories.size > 0) {
        cancel();
        routeInspectionActions.clearComparisonTrajectories();
        showStatus('已清除当前路径比对轨迹');
        return;
      }
      await overlayTopFlights(routeId, options);
    },
    [cancel, overlayTopFlights],
  );

  const toggleSingleFlight = useCallback(
    async (routeId: string, item: FlightItem) => {
      const { comparisonRouteId, comparisonTrajectories } = useRouteInspectionStore.getState();
      if (comparisonRouteId === routeId && comparisonTrajectories.has(item.flight_key)) {
        routeInspectionActions.toggleComparisonTrajectory({
          routeId,
          entry: comparisonTrajectories.get(item.flight_key)!,
        });
        return;
      }
      setBusyFlightKey(item.flight_key);
      try {
        const entry = await loadFlightEntry(queryClient, {
          flight_key: item.flight_key,
          label: item.flight_id,
          pathVisible: false,
        });
        routeInspectionActions.toggleComparisonTrajectory({
          routeId,
          entry: {
            flightKey: item.flight_key,
            label: String(item.flight_number || item.flight_id),
            geometry: entry.geometry,
          },
        });
      } catch (failure) {
        if (!isAborted(failure)) {
          showError(failure instanceof Error ? failure.message : '比对轨迹加载失败');
        }
      } finally {
        setBusyFlightKey(current => (current === item.flight_key ? null : current));
      }
    },
    [queryClient],
  );

  return {
    loadingRouteId,
    busyFlightKey,
    overlayTopFlights,
    toggleTopFlights,
    toggleSingleFlight,
    cancel,
  };
}
