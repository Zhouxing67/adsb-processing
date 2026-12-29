import type { RouteListQuery, RouteSelectionQuery } from './client';
import { api } from './client';
import { queryOptions } from '@tanstack/react-query';

export const routeQueryKeys = {
  all: ['routes'] as const,
  libraries: () => [...routeQueryKeys.all, 'library'] as const,
  stems: (graph: string) => [...routeQueryKeys.libraries(), 'stems', graph] as const,
  parts: (graph: string, kind: string, id: string) =>
    [...routeQueryKeys.libraries(), 'parts', graph, kind, id] as const,
  libraryLists: () => [...routeQueryKeys.libraries(), 'list'] as const,
  library: (params: RouteListQuery) => [...routeQueryKeys.libraryLists(), params] as const,
  filteredSelection: (params: RouteSelectionQuery) => [...routeQueryKeys.libraries(), 'filtered-selection', params] as const,
  geometries: () => [...routeQueryKeys.all, 'geometry'] as const,
  inspectionPage: (ids: string[]) => [...routeQueryKeys.geometries(), 'page', ids] as const,
  geometry: (id: string) => [...routeQueryKeys.geometries(), id] as const,
  coverage: () => [...routeQueryKeys.all, 'coverage'] as const,
};

export function stemOptions(graph: string) {
  return queryOptions({
    queryKey: routeQueryKeys.stems(graph),
    queryFn: async ({ signal }) => {
      const data = await api.stems(signal);
      if (data.graph_id !== graph) throw new Error('路网已变更');
      return data;
    },
    retry: false,
    staleTime: 5 * 60_000,
    gcTime: 10 * 60_000,
    refetchOnWindowFocus: false,
  });
}

export function partsOptions(graph: string, kind: 'route_id' | 'flight_key', id: string) {
  return queryOptions({
    queryKey: routeQueryKeys.parts(graph, kind, id),
    queryFn: async ({ signal }) => {
      const parts = await api.pathParts(kind, id, signal);
      if (parts.graph_id !== graph) throw new Error('路网已变更');
      return parts;
    },
    enabled: !!id && !!graph,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
}

export function routeGeometryOptions(id: string) {
  return queryOptions({
    queryKey: routeQueryKeys.geometry(id),
    queryFn: ({ signal }) => api.routeGeometry(id, signal),
    staleTime: 5 * 60_000,
  });
}
