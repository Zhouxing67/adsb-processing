import type { RouteListQuery, RouteSelectionQuery } from './client';
import { api } from './client';
import { queryOptions } from '@tanstack/react-query';

export const routeQueryKeys = {
  all: ['routes'] as const,
  libraries: () => [...routeQueryKeys.all, 'library'] as const,
  libraryLists: () => [...routeQueryKeys.libraries(), 'list'] as const,
  library: (params: RouteListQuery) => [...routeQueryKeys.libraryLists(), params] as const,
  filteredSelection: (params: RouteSelectionQuery) => [...routeQueryKeys.libraries(), 'filtered-selection', params] as const,
  geometries: () => [...routeQueryKeys.all, 'geometry'] as const,
  inspectionPage: (ids: string[]) => [...routeQueryKeys.geometries(), 'page', ids] as const,
  geometry: (id: string) => [...routeQueryKeys.geometries(), id] as const,
  anomalies: () => [...routeQueryKeys.all, 'anomalies'] as const,
  anomalyResult: (routeIds: readonly string[]) => [...routeQueryKeys.anomalies(), [...routeIds].sort()] as const,
  coverage: () => [...routeQueryKeys.all, 'coverage'] as const,
  flightsAll: () => [...routeQueryKeys.all, 'flights'] as const,
  flights: (routeId: string) => [...routeQueryKeys.flightsAll(), routeId] as const,
};

export function routeGeometryOptions(id: string) {
  return queryOptions({
    queryKey: routeQueryKeys.geometry(id),
    queryFn: ({ signal }) => api.routeGeometry(id, signal),
    staleTime: 5 * 60_000,
    gcTime: Infinity,
  });
}

export function routeFlightsOptions(routeId: string) {
  return queryOptions({
    queryKey: routeQueryKeys.flights(routeId),
    queryFn: ({ signal }) => api.routeFlights(routeId, 50, signal),
  });
}

export function routeAnomalyOptions(routeIds: readonly string[]) {
  return queryOptions({
    queryKey: routeQueryKeys.anomalyResult(routeIds),
    queryFn: ({ signal }) => api.detectRouteAnomalies({ route_ids: [...routeIds] }, signal),
    staleTime: Infinity,
    retry: false,
  });
}
