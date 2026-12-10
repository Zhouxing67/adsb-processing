import { useQueries } from '@tanstack/react-query';
import { ApiError } from '@/api/client';
import { flightDetailOptions } from '@/api/flightQueries';
import type { FlightItem } from '@/api/types';
import { useRetainedRowAnchors, useRetainedRows, type DisplayRow } from '@/features/shared/useRetainedRows';

export type FlightDisplayRow = DisplayRow<FlightItem>;
const getKey = (item: FlightItem) => item.flight_key;
export function useRetainedFlightRows(scope: string, items: FlightItem[], ready: boolean) {
  const { entries, items: visibleItems, clear } = useRetainedRowAnchors(scope, items, getKey, ready);
  const details = useQueries({ queries: entries.map(entry => flightDetailOptions(entry.item.flight_key)),
    combine: results => ({
      anchors: entries.flatMap((entry, index) => {
        const query = results[index];
        if (query.error instanceof ApiError && query.error.status === 404) return [];
        return [{ ...entry, item: query.data ? { ...entry.item, ...query.data.summary, match: query.data.match } : entry.item,
          label: query.isError ? '读取失败' : '暂留' }];
      }),
      error: results.find(query => query.error && !(query.error instanceof ApiError && query.error.status === 404))?.error?.message ?? '',
    }),
  });
  const rows = useRetainedRows(visibleItems, details.anchors, getKey);
  return { rows, clear, error: details.error ? `暂留航班读取失败：${details.error}` : '' };
}
