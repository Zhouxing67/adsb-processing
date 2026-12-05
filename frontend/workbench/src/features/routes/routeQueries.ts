import type { RouteListQuery, RouteSelectionQuery } from '@/api/client';
import { api } from '@/api/client';
import type { StandCluster } from '@/api/types';
import type { TableSortState } from '@/components/ui/workbench-shell';
import { resolveEffectiveStands } from '@/domain/features';
import { queryOptions } from '@tanstack/react-query';
import type { RouteFilters } from './RouteFilterBar';

export type RouteSortColumn = 'flight_count' | 'total_length_m' | 'edge_count';

export function routeSelectionParams(
  filters: RouteFilters,
  standClusters: StandCluster[],
): RouteSelectionQuery {
  const effectiveStands = resolveEffectiveStands(
    filters.stands,
    filters.clusterIds,
    standClusters,
  );
  return {
    q: filters.query.trim() || undefined,
    movement: filters.movement || undefined,
    stand_refs: effectiveStands.length > 0 ? effectiveStands : undefined,
    runway_refs: filters.runways.length > 0 ? filters.runways : undefined,
    runway_interface_node: filters.runwayInterfaceNode.trim() || undefined,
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
