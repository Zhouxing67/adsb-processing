import { api } from '@/api/client';
import type { BatchRouteReviewResponse, RouteGeometry, RouteItem, RouteList } from '@/api/types';
import { flightQueryKeys } from '@/api/flightQueries';
import { mapActions } from '@/state/map/mapActions';
import type { MapRouteInput } from '@/state/map/useMapLayerStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { showError } from '@/state/notifications/useStatusStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import type { QueryClient } from '@tanstack/react-query';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { routeQueryKeys } from '@/api/routeQueries';

export interface UpdateRouteReviewVariables {
  routeId: string;
  status: string;
  note?: string | null;
}

export interface BatchUpdateRouteReviewVariables {
  routeIds: string[];
  status: string;
  note?: string | null;
}

export async function invalidateRouteCaches(queryClient: QueryClient) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.libraries() }),
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.coverage() }),
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.flightsAll() }),
    queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() }),
  ]);
}

function syncAnomalyStatuses(routeIds: ReadonlySet<string>, status: string) {
  const anomalyResult = useRouteInspectionStore.getState().routeAnomalyResult;
  if (!anomalyResult?.items.some(item => routeIds.has(item.route_id))) return;
  routeInspectionActions.setAnomalies({
    result: {
      ...anomalyResult,
      items: anomalyResult.items.map(item =>
        routeIds.has(item.route_id) ? { ...item, status } : item,
      ),
    },
  });
}

function syncSingleRouteReview(queryClient: QueryClient, updated: RouteItem) {
  queryClient.setQueriesData<RouteList>({ queryKey: routeQueryKeys.libraryLists() }, current => {
    if (!current) return current;
    const previous = current.items.find(item => item.route_id === updated.route_id);
    if (!previous) return current;
    const nextCounts = { ...current.status_counts };
    if (previous.status !== updated.status) {
      nextCounts[previous.status] = Math.max(0, (nextCounts[previous.status] ?? 0) - 1);
      nextCounts[updated.status] = (nextCounts[updated.status] ?? 0) + 1;
    }
    return {
      ...current,
      status_counts: nextCounts,
      items: current.items.map(item => (item.route_id === updated.route_id ? updated : item)),
    };
  });
  queryClient.setQueryData<RouteGeometry>(routeQueryKeys.geometry(updated.route_id), current =>
    current ? { ...current, route: updated } : current,
  );
  const existingMapRoute = useMapLayerStore.getState().routesLayer.entries.get(updated.route_id);
  if (existingMapRoute) {
    mapActions.setRoute({
      routeId: updated.route_id,
      value: { ...existingMapRoute, geometry: { ...existingMapRoute.geometry, route: updated } },
    });
  }
  syncAnomalyStatuses(new Set([updated.route_id]), updated.status);
}

function syncBatchRouteReview(
  queryClient: QueryClient,
  summary: BatchRouteReviewResponse,
  note: string | null | undefined,
) {
  const mapEntries = useMapLayerStore.getState().routesLayer.entries;
  const updates: Array<{ routeId: string; value: MapRouteInput }> = [];
  for (const routeId of summary.route_ids) {
    const existingMapRoute = mapEntries.get(routeId);
    if (existingMapRoute) {
      const nextRoute: RouteItem = {
        ...existingMapRoute.geometry.route,
        status: summary.status,
        ...(note !== undefined ? { note } : {}),
      };
      updates.push({
        routeId,
        value: { ...existingMapRoute, geometry: { ...existingMapRoute.geometry, route: nextRoute } },
      });
    }
    queryClient.setQueryData<RouteGeometry>(routeQueryKeys.geometry(routeId), current =>
      current
        ? {
            ...current,
            route: {
              ...current.route,
              status: summary.status,
              ...(note !== undefined ? { note } : {}),
            },
          }
        : current,
    );
  }
  mapActions.addRoutes({ entries: updates, preserveVisibility: true });
  syncAnomalyStatuses(new Set(summary.route_ids), summary.status);
}

export function useUpdateRouteReview(options?: {
  onSuccess?: (updated: RouteItem) => void;
  errorMessage?: string;
}) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ routeId, status, note }: UpdateRouteReviewVariables) =>
      api.updateRouteReview(routeId, { status, note, clear_note: note === null }),
    onSuccess: async updated => {
      syncSingleRouteReview(queryClient, updated);
      options?.onSuccess?.(updated);
      await invalidateRouteCaches(queryClient);
    },
    onError: failure => {
      showError(failure instanceof Error ? failure.message : (options?.errorMessage ?? '路径审校更新失败'));
    },
  });
}

export function useBatchUpdateRouteReview(options?: {
  onSuccess?: (summary: BatchRouteReviewResponse) => void;
  errorMessage?: string;
}) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ routeIds, status, note }: BatchUpdateRouteReviewVariables) =>
      api.batchUpdateRouteReview(routeIds, status, note, note === null),
    onSuccess: async (summary, variables) => {
      syncBatchRouteReview(queryClient, summary, variables.note);
      options?.onSuccess?.(summary);
      await invalidateRouteCaches(queryClient);
    },
    onError: failure => {
      showError(failure instanceof Error ? failure.message : (options?.errorMessage ?? '批量路径审校失败'));
    },
  });
}
