import type { RouteListQuery } from '@/api/client';
import type { RouteAnomalyItem, RouteItem } from '@/api/types';
import type { RouteFilters } from './RouteFilterBar';

export function anomalyToRouteItem(item: RouteAnomalyItem, currentGraphId: string): RouteItem {
  return {
    route_id: item.route_id,
    graph_id: currentGraphId,
    matches_current_graph: true,
    movement: item.movement,
    stand_ref: item.stand_ref,
    runway_ref: item.runway_ref,
    runway_interface_node: '',
    edge_count: 0,
    total_length_m: item.total_length_m,
    flight_count: item.flight_count,
    status: item.status,
    source: 'matched',
    note: null,
    created_at: null,
    updated_at: null,
  };
}

export function routeListParams(filters: RouteFilters, page: number, pageSize: number): RouteListQuery {
  return {
    q: filters.query.trim() || undefined,
    movement: filters.movement || undefined,
    stand_ref: filters.stand || undefined,
    runway_ref: filters.runway || undefined,
    status: filters.status || undefined,
    all_graphs: filters.allGraphs || undefined,
    page,
    page_size: pageSize,
  };
}

export const routeQueryKeys = {
  all: ['routes'] as const,
  libraries: () => [...routeQueryKeys.all, 'library'] as const,
  library: (params: RouteListQuery) => [...routeQueryKeys.libraries(), params] as const,
  coverage: () => [...routeQueryKeys.all, 'coverage'] as const,
};
