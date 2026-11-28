import type { RouteListQuery } from '@/api/client';
import type { RouteFilters } from './RouteFilterBar';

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
