import { api } from '@/api/client';
import type { FlightItem } from '@/api/types';
import { isAborted, loadFlightEntry } from '@/features/map/mapEntries';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import type { RouteComparisonInput } from '@/state/routes/useRouteInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import type { QueryClient } from '@tanstack/react-query';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';
import { routeQueryKeys } from '@/api/routeQueries';

export const ROUTE_COMPARISON_LIMIT = 5;

/** Pure async helper for single-flight comparison toggle with epoch + intent protection. */
export async function toggleSingleComparisonFlight(
  queryClient: QueryClient,
  routeId: string,
  item: Pick<FlightItem, 'flight_key' | 'flight_id' | 'flight_number'>,
  signal?: AbortSignal,
): Promise<boolean> {
  const request = routeInspectionActions.requestSingleComparison({
    routeId,
    flightKey: item.flight_key,
  });
  if (request.action === 'removed') return false;

  try {
    const entry = await loadFlightEntry(
      queryClient,
      {
        flight_key: item.flight_key,
        label: item.flight_id,
        pathVisible: false,
      },
      signal,
    );
    return routeInspectionActions.commitSingleComparison({
      epoch: request.epoch,
      routeId,
      entry: {
        flightKey: item.flight_key,
        label: String(item.flight_number || item.flight_id),
        geometry: entry.geometry,
      },
    });
  } catch (failure) {
    routeInspectionActions.rollbackSingleComparison({
      epoch: request.epoch,
      routeId,
      flightKey: item.flight_key,
    });
    if (!isAborted(failure)) {
      const current = useRouteInspectionStore.getState();
      if (current.comparisonEpoch === request.epoch) {
        showError(failure instanceof Error ? failure.message : '比对轨迹加载失败');
      }
    }
    return false;
  }
}

/** Loads and toggles comparison flight trajectories owned exclusively by route inspection. */
export function useRouteComparisonOverlay() {
  const queryClient = useQueryClient();
  const [loadingRouteId, setLoadingRouteId] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const batchEpochRef = useRef(0);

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
      const epoch = routeInspectionActions.beginComparisonBatch();
      batchEpochRef.current = epoch;
      setLoadingRouteId(routeId);

      try {
        let items = options?.items;
        if (!items) {
          const data = await queryClient.fetchQuery({
            queryKey: routeQueryKeys.flights(routeId),
            queryFn: ({ signal }) => api.routeFlights(routeId, 50, signal),
          });
          if (controller.signal.aborted || useRouteInspectionStore.getState().comparisonEpoch !== epoch) return;
          items = data.items;
        }

        const sample = items.slice(0, ROUTE_COMPARISON_LIMIT);
        if (sample.length === 0) {
          if (!options?.silentIfEmpty && useRouteInspectionStore.getState().comparisonEpoch === epoch) {
            showStatus('该路径暂无支撑航班轨迹可叠加');
          }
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

        if (controller.signal.aborted || useRouteInspectionStore.getState().comparisonEpoch !== epoch) return;
        const valid = loaded.filter((item): item is RouteComparisonInput => item !== null);
        if (valid.length === 0) {
          showError('比对轨迹加载失败');
          return;
        }
        if (routeInspectionActions.commitComparisonBatch({ epoch, routeId, entries: valid })) {
          showStatus(`已叠加 ${valid.length} 条路径比对轨迹`);
        }
      } catch (failure) {
        if (!isAborted(failure) && useRouteInspectionStore.getState().comparisonEpoch === epoch) {
          showError(failure instanceof Error ? failure.message : '叠加比对轨迹失败');
        }
      } finally {
        if (batchEpochRef.current === epoch) {
          setLoadingRouteId(null);
        }
      }
    },
    [queryClient],
  );

  const toggleTopFlights = useCallback(
    async (routeId: string, options?: { items?: FlightItem[] }) => {
      const { comparisonRouteId, comparisonDesiredSlots } = useRouteInspectionStore.getState();
      if (comparisonRouteId === routeId && comparisonDesiredSlots.size > 0) {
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
    (routeId: string, item: FlightItem) => toggleSingleComparisonFlight(queryClient, routeId, item),
    [queryClient],
  );

  return {
    loadingRouteId,
    overlayTopFlights,
    toggleTopFlights,
    toggleSingleFlight,
    cancel,
  };
}
