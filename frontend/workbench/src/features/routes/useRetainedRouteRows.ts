import { useQueries } from '@tanstack/react-query';
import { ApiError } from '@/api/client';
import { routeGeometryOptions } from '@/api/routeQueries';
import type { RouteItem } from '@/api/types';
import { useRetainedRowAnchors, useRetainedRows } from '@/features/shared/useRetainedRows';

const getKey = (item: RouteItem) => item.route_id;
export function useRetainedRouteRows(scope: string, items: RouteItem[], ready: boolean) {
  const { entries, items: visibleItems, clear } = useRetainedRowAnchors(scope, items, getKey, ready);
  const anchors = useQueries({
    queries: entries.map(entry => routeGeometryOptions(entry.item.route_id)),
    combine: results => entries.map((entry, index) => {
      const query = results[index];
      if (query.error instanceof ApiError && query.error.status === 404) {
        return { ...entry, item: { ...entry.item, flight_count: 0 }, label: '已删除' };
      }
      return {
        ...entry,
        item: query.data ? query.data.route : entry.item,
        label: query.isError ? '读取失败' : '暂留',
      };
    }),
  });
  const rows = useRetainedRows(visibleItems, anchors, getKey);
  return { rows, clear };
}
