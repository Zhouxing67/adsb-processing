import type { RouteListQuery, RouteSelectionQuery } from '@/api/client';
import { api } from '@/api/client';
import type { StandCluster } from '@/api/types';
import type { TableSortState } from '@/components/ui/workbench-shell';
import { queryOptions } from '@tanstack/react-query';
import type { RouteFilters } from './RouteFilterBar';

export type RouteSortColumn = 'flight_count' | 'total_length_m' | 'edge_count';

export function routeSelectionParams(
  filters: RouteFilters,
  standClusters: StandCluster[],
): RouteSelectionQuery {
  const cluster = filters.clusterId
    ? standClusters.find(item => String(item.c_id) === filters.clusterId)
    : undefined;
  return {
    q: filters.query.trim() || undefined,
    movement: filters.movement || undefined,
    stand_ref: filters.stand || undefined,
    stand_refs: cluster?.stand_refs.length ? cluster.stand_refs : undefined,
    runway_ref: filters.runway || undefined,
    status: filters.status || undefined,
    all_graphs: filters.allGraphs || undefined,
  };
}

export function routeListParams(
  filters: RouteFilters,
  standClusters: StandCluster[],
  page: number,
  pageSize: number,
  sort?: TableSortState<RouteSortColumn>,
): RouteListQuery {
  return {
    ...routeSelectionParams(filters, standClusters),
    sort_by: sort?.sortBy ?? undefined,
    sort_dir: sort?.sortBy ? sort.sortDir : undefined,
    page,
    page_size: pageSize,
  };
}

export const routeQueryKeys = {
  all: ['routes'] as const,
  libraries: () => [...routeQueryKeys.all, 'library'] as const,
  library: (params: RouteListQuery) => [...routeQueryKeys.libraries(), params] as const,
  filteredSelection: (params: RouteSelectionQuery, snapshot: number) => [...routeQueryKeys.all, 'filtered-selection', params, snapshot] as const,
  geometry: (id: string) => [...routeQueryKeys.all, 'geometry', id] as const,
  coverage: () => [...routeQueryKeys.all, 'coverage'] as const,
  flightsAll: () => [...routeQueryKeys.all, 'flights'] as const,
  flights: (routeId: string) => [...routeQueryKeys.flightsAll(), routeId] as const,
};

export function routeGeometryOptions(id: string) {
  return queryOptions({ queryKey: routeQueryKeys.geometry(id), queryFn: ({ signal }) => api.routeGeometry(id, signal), staleTime: 5 * 60_000 });
}
