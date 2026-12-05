import type { FlightCatalogueQuery, FlightSelectionQuery, MatchStatusQuery } from '@/api/client';
import { api } from '@/api/client';
import { queryOptions } from '@tanstack/react-query';

export const flightQueryKeys = {
  all: ['flights'] as const,
  catalogues: () => [...flightQueryKeys.all, 'catalogue'] as const,
  catalogue: (params: FlightCatalogueQuery) => [...flightQueryKeys.catalogues(), params] as const,
  details: () => [...flightQueryKeys.all, 'detail'] as const,
  detail: (key: string, page: number, allFields: boolean) =>
    [...flightQueryKeys.details(), key, page, allFields] as const,
  existingKeys: (keys: string[]) => [...flightQueryKeys.all, 'existing-keys', keys] as const,
  filteredSelection: (params: FlightSelectionQuery) => [...flightQueryKeys.catalogues(), 'filtered-selection', params] as const,
  geometries: () => [...flightQueryKeys.all, 'geometry'] as const,
  geometry: (key: string) => [...flightQueryKeys.geometries(), key] as const,
  matchedGeometry: (key: string, taskId: string | null, status: string) =>
    [...flightQueryKeys.all, 'matched-geometry', key, taskId, status] as const,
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
