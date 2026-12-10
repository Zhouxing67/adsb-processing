import { api } from '@/api/client';
import type { BatchRouteReviewResponse, RouteGeometry, RouteItem, RouteList } from '@/api/types';
import { flightQueryKeys } from '@/api/flightQueries';
import { showError } from '@/state/notifications/useStatusStore';
import type { QueryClient } from '@tanstack/react-query';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { routeQueryKeys } from '@/api/routeQueries';

interface UpdateRouteReviewVariables {
  routeId: string;
  status: string;
  note?: string | null;
}

interface BatchUpdateRouteReviewVariables {
  routeIds: string[];
  status: string | null;
  note?: string | null;
}

export async function invalidateRouteCaches(queryClient: QueryClient) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.libraries() }),
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.coverage() }),
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.anomalies() }),
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.flightsAll() }),
    queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() }),
  ]);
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
}

function syncBatchRouteReview(
  queryClient: QueryClient,
  summary: BatchRouteReviewResponse,
  note: string | null | undefined,
) {
  for (const routeId of summary.route_ids) {
    queryClient.setQueryData<RouteGeometry>(routeQueryKeys.geometry(routeId), current =>
      current
        ? {
            ...current,
            route: {
              ...current.route,
              ...(summary.status !== null ? { status: summary.status } : {}),
              ...(note !== undefined ? { note } : {}),
            },
          }
        : current,
    );
  }
}

export function useUpdateRouteReview(options?: {
  prepare?: (variables: UpdateRouteReviewVariables) => (() => void) | undefined;
  onSuccess?: (updated: RouteItem, variables: UpdateRouteReviewVariables) => void;
  errorMessage?: string;
}) {
  const queryClient = useQueryClient();
  return useMutation({
    onMutate: (variables: UpdateRouteReviewVariables) => options?.prepare?.(variables),
    mutationFn: ({ routeId, status, note }: UpdateRouteReviewVariables) =>
      api.updateRouteReview(routeId, { status, note, clear_note: note === null }),
    onSuccess: async (updated, variables, retain) => {
      retain?.();
      syncSingleRouteReview(queryClient, updated);
      options?.onSuccess?.(updated, variables);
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
