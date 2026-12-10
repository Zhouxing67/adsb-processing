import { useCallback } from 'react';
import { useQueries, useQuery } from '@tanstack/react-query';
import { api, type RouteSelectionQuery } from '@/api/client';
import { routeGeometryOptions, routeQueryKeys } from '@/api/routeQueries';
import type { RouteItem } from '@/api/types';
import { useRetainedRowAnchors, useRetainedRows } from '@/features/shared/useRetainedRows';

const getKey = (item: RouteItem) => item.route_id;
export function useRetainedRouteRows(scope: string, items: RouteItem[], params: RouteSelectionQuery) {
  const { entries, capture, clear, trackRows } = useRetainedRowAnchors(scope, items, getKey);
  const membership = useQuery({ queryKey: routeQueryKeys.filteredSelection(params),
    queryFn: ({ signal }) => api.filteredRoutes(params, signal), enabled: entries.length > 0, retry: false });
  const details = useQueries({ queries: entries.map(entry => routeGeometryOptions(entry.item.route_id)),
    combine: results => results.map(({ data, error }) => ({ data, error })) });
  const resolveItem = useCallback((item: RouteItem, index: number) => details[index]?.data?.route ?? item, [details]);
  const matchesFilter = useCallback((item: RouteItem) => membership.isSuccess && !membership.isFetching
    ? membership.data.route_ids.includes(item.route_id) : undefined,
  [membership.isSuccess, membership.isFetching, membership.data]);
  const retentionLabel = useCallback((_item: RouteItem, index: number) => details[index]?.error ? '数据读取失败'
    : membership.isError ? '筛选校验失败'
    : membership.isFetching || !membership.isSuccess ? '筛选校验中' : '已不符合筛选',
  [details, membership.isError, membership.isFetching, membership.isSuccess]);
  const rows = useRetainedRows({ items, anchors: entries, getKey, resolveItem, matchesFilter, retentionLabel });
  trackRows(rows);
  return { rows, capture, clear };
}
