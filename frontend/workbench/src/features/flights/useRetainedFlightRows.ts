import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQueries, useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { flightDetailOptions, flightQueryKeys } from '@/api/flightQueries';
import type { FlightSelectionQuery } from '@/api/client';
import type { FlightItem } from '@/api/types';

interface RetainedItem { item: FlightItem; index: number }
export interface FlightDisplayRow { item: FlightItem; retained: boolean; retentionLabel?: string }

/** Presentation-only anchors; current values and filter membership remain in Query. */
export function useRetainedFlightRows(scope: string, items: FlightItem[], params: FlightSelectionQuery) {
  const [anchors, setAnchors] = useState<{ scope: string; entries: RetainedItem[] }>({ scope, entries: [] });
  useEffect(() => {
    setAnchors(current => current.scope === scope ? current : { scope, entries: [] });
  }, [scope]);
  const entries = useMemo(() => anchors.scope === scope ? anchors.entries : [], [anchors, scope]);
  const membership = useQuery({
    queryKey: flightQueryKeys.filteredSelection(params),
    queryFn: ({ signal }) => api.filteredFlights(params, signal),
    enabled: entries.length > 0,
    retry: false,
  });
  const details = useQueries({ queries: entries.map(entry => flightDetailOptions(entry.item.flight_key)) });
  const rows: FlightDisplayRow[] = items.map(item => ({ item, retained: false }));
  const currentIds = new Set(items.map(item => item.flight_key));
  const matchingIds = membership.isSuccess && !membership.isFetching ? new Set(membership.data.flight_keys) : null;
  entries.forEach((entry, index) => {
    if (currentIds.has(entry.item.flight_key) || matchingIds?.has(entry.item.flight_key)) return;
    const detail = details[index]?.data;
    const item = detail ? { ...entry.item, ...detail.summary, match: detail.match } : entry.item;
    const retentionLabel = details[index]?.error ? '数据读取失败'
      : membership.isError ? '筛选校验失败'
      : membership.isFetching || !membership.isSuccess ? '筛选校验中' : '已不符合筛选';
    rows.splice(Math.min(entry.index, rows.length), 0, { item, retained: true, retentionLabel });
  });
  const live = useRef({ scope, rows });
  live.current = { scope, rows };
  const capture = useCallback((key: string) => {
    const snapshot = live.current;
    const index = snapshot.rows.findIndex(row => row.item.flight_key === key);
    const item = snapshot.rows[index]?.item;
    return () => {
      if (!item || snapshot.scope !== live.current.scope) return;
      setAnchors(current => {
        const prior = current.scope === snapshot.scope ? current.entries : [];
        if (prior.some(entry => entry.item.flight_key === key)) return current;
        return { scope: snapshot.scope, entries: [...prior, { item, index }].sort((a, b) => a.index - b.index) };
      });
    };
  }, []);
  const clear = useCallback(() => setAnchors({ scope: live.current.scope, entries: [] }), []);
  const error = membership.error ?? details.find(query => query.error)?.error;
  return { rows, capture, clear, error: error ? `暂留航班读取失败：${error.message}` : '' };
}
