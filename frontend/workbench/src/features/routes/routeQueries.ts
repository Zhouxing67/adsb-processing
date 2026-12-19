import type { RouteListQuery, RouteSelectionQuery } from '@/api/client';
import type { StandCluster } from '@/api/types';
import type { TableSortState } from '@/components/ui/workbench-shell';
import { resolveEffectiveStands } from '@/domain/features';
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
    runway_interface_nodes: filters.runwayInterfaceNodes,
    status: filters.status || undefined,
    anomaly_status: filters.anomalyStatus || undefined,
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
