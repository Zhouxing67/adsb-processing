import type { FlightCatalogueQuery, FlightSelectionQuery, MatchStatusQuery } from '@/api/client';
import { api } from '@/api/client';
import type { FlightGeometry } from '@/api/types';
import type { QueryClient } from '@tanstack/react-query';
import { queryOptions } from '@tanstack/react-query';

export const flightQueryKeys = {
  all: ['flights'] as const,
  catalogues: () => [...flightQueryKeys.all, 'catalogue'] as const,
  catalogue: (params: FlightCatalogueQuery) => [...flightQueryKeys.catalogues(), params] as const,
  details: () => [...flightQueryKeys.all, 'detail'] as const,
  detail: (key: string, page: number, allFields: boolean) =>
    [...flightQueryKeys.details(), key, page, allFields] as const,
  filteredSelection: (params: FlightSelectionQuery) => [...flightQueryKeys.catalogues(), 'filtered-selection', params] as const,
  geometries: () => [...flightQueryKeys.all, 'geometry'] as const,
  geometry: (key: string) => [...flightQueryKeys.geometries(), key] as const,
  matchStatus: (matchRun: string, params: MatchStatusQuery) =>
    [...flightQueryKeys.all, 'match-status', matchRun, params] as const,
};

export function flightDetailOptions(key: string, page = 1, allFields = false) {
  return queryOptions({
    queryKey: flightQueryKeys.detail(key, page, allFields),
    queryFn: ({ signal }) => api.detail(key, page, allFields, signal),
    staleTime: 30_000,
  });
}

export function flightGeometryOptions(key: string) {
  return queryOptions({
    queryKey: flightQueryKeys.geometry(key),
    queryFn: ({ signal }) => api.geometry(key, signal),
    staleTime: 5 * 60_000,
  });
}

/** Clear stale matched paths in the single TanStack Query geometry cache while preserving raw trajectories. */
export function invalidateCachedFlightMatches(queryClient: QueryClient, flightKeys: string[]) {
  for (const key of flightKeys) {
    queryClient.setQueryData<FlightGeometry>(flightQueryKeys.geometry(key), existing => {
      if (!existing) return existing;
      if (!existing.path && existing.match.status === 'unmatched') return existing;
      return {
        ...existing,
        path: null,
        match: {
          ...existing.match,
          status: 'unmatched',
          error: null,
          error_kind: null,
          failure_type: null,
          has_path: false,
          task_id: null,
        },
      };
    });
  }
}
