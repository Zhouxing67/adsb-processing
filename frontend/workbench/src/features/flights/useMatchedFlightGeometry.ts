import { api } from '@/api/client';
import type { MatchStatus } from '@/api/types';
import { flightQueryKeys } from '@/features/flights/flightQueries';
import { createConcurrencyLimiter } from '@/lib/async';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { useQueries } from '@tanstack/react-query';
import { useEffect, useMemo, useRef } from 'react';

/** Geometry retries continue independently after the matching task has completed. */
export function useMatchedFlightGeometry(status: MatchStatus | undefined, onError: (message: string) => void) {
  const flights = useMapLayerStore(store => store.flightsLayer.entries);
  const load = useMemo(() => createConcurrencyLimiter(5), []);
  const latest = new Map(status?.tasks.flatMap(task => task.items.map(item => [item.flight_key, item] as const)));
  const changed = [...latest.values()].filter(result => {
    const entry = flights.get(result.flight_key);
    return entry && (entry.geometry.match.status !== result.status || entry.geometry.match.task_id !== result.task_id);
  });
  const queries = useQueries({
    queries: changed.map(result => ({
      queryKey: flightQueryKeys.matchedGeometry(result.flight_key, result.task_id, result.status),
      queryFn: ({ signal }: { signal: AbortSignal }) => load(() => api.geometry(result.flight_key, signal), signal),
      staleTime: Infinity,
      retry: 2,
    })),
  });
  const queriesRef = useRef(queries);
  queriesRef.current = queries;
  const querySig = queries.map(query => `${query.dataUpdatedAt}:${query.errorUpdatedAt}`).join('|');
  const reportedErrors = useRef(new Set<unknown>());
  useEffect(() => {
    const currentQueries = queriesRef.current;
    const store = useMapLayerStore.getState();
    const entries = currentQueries.flatMap(query => {
      if (!query.data) return [];
      const key = query.data.flight_key;
      const entry = store.flightsLayer.entries.get(key);
      return entry && entry.geometry !== query.data ? [{ key, value: { ...entry, geometry: query.data } }] : [];
    });
    if (entries.length) store.dispatchMapLayer({ type: 'map-flights-batch', entries });
    for (const query of currentQueries) {
      if (!query.error || reportedErrors.current.has(query.error)) continue;
      reportedErrors.current.add(query.error);
      onError(`地图几何更新失败：${query.error.message}`);
    }
  }, [querySig, onError]);
}
