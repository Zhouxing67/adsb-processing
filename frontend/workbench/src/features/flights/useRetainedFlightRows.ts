import { useCallback } from 'react';
import { useRetainedRowAnchors, useRetainedRows, type DisplayRow } from '@/features/shared/useRetainedRows';
import { useQueries, useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { flightDetailOptions, flightQueryKeys } from '@/api/flightQueries';
import type { FlightSelectionQuery } from '@/api/client';
import type { FlightItem } from '@/api/types';

export type FlightDisplayRow = DisplayRow<FlightItem>;
const getKey = (item: FlightItem) => item.flight_key;

/** Flight records and membership are read from their existing Query caches. */
export function useRetainedFlightRows(scope: string, items: FlightItem[], params: FlightSelectionQuery) {
  const { entries, capture, clear, trackRows } = useRetainedRowAnchors(scope, items, getKey);
  const membership = useQuery({
    queryKey: flightQueryKeys.filteredSelection(params),
    queryFn: ({ signal }) => api.filteredFlights(params, signal),
    enabled: entries.length > 0,
    retry: false,
  });
  const details = useQueries({
    queries: entries.map(entry => flightDetailOptions(entry.item.flight_key)),
    combine: results => results.map(({ data, error }) => ({ data, error })),
  });
  const resolveItem = useCallback((item: FlightItem, index: number) => {
    const detail = details[index]?.data;
    return detail ? { ...item, ...detail.summary, match: detail.match } : item;
  }, [details]);
  const matchesFilter = useCallback((item: FlightItem) => membership.isSuccess && !membership.isFetching
    ? membership.data.flight_keys.includes(item.flight_key) : undefined,
  [membership.isSuccess, membership.isFetching, membership.data]);
  const retentionLabel = useCallback((_item: FlightItem, index: number) => details[index]?.error ? '数据读取失败'
    : membership.isError ? '筛选校验失败'
    : membership.isFetching || !membership.isSuccess ? '筛选校验中' : '已不符合筛选',
  [details, membership.isError, membership.isFetching, membership.isSuccess]);
  const rows = useRetainedRows({ items, anchors: entries, getKey, resolveItem, matchesFilter, retentionLabel });
  trackRows(rows);
  const error = membership.error ?? details.find(query => query.error)?.error;
  return { rows, capture, clear, error: error ? `暂留航班读取失败：${error.message}` : '' };
}
