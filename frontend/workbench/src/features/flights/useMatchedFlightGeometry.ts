import { flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import type { FlightGeometry, MatchStatus } from '@/api/types';
import { createConcurrencyLimiter } from '@/lib/async';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useRef } from 'react';

/** Refresh TanStack Query's single flight geometry cache whenever a displayed flight's match state changes. */
export function useMatchedFlightGeometry(status: MatchStatus | undefined, onError: (message: string) => void) {
  const queryClient = useQueryClient();
  const flights = useMapLayerStore(store => store.flightsLayer.entries);
  const load = useMemo(() => createConcurrencyLimiter(5), []);
  const requestedSigRef = useRef(new Map<string, string>());

  useEffect(() => {
    if (!status) return;
    const latest = new Map(status.tasks.flatMap(task => task.items.map(item => [item.flight_key, item] as const)));
    for (const result of latest.values()) {
      if (!flights.has(result.flight_key)) continue;
      const cached = queryClient.getQueryData<FlightGeometry>(flightQueryKeys.geometry(result.flight_key));
      if (cached && cached.match.status === result.status && cached.match.task_id === result.task_id) continue;
      const sig = `${result.task_id ?? ''}:${result.status}`;
      if (requestedSigRef.current.get(result.flight_key) === sig) continue;
      requestedSigRef.current.set(result.flight_key, sig);

      void load(() =>
        queryClient.fetchQuery({
          ...flightGeometryOptions(result.flight_key),
          staleTime: 0,
          retry: 2,
        }),
      ).catch(error => {
        if (error instanceof Error && error.name === 'AbortError') return;
        const message = error instanceof Error ? error.message : '未知错误';
        onError(`地图几何更新失败：${message}`);
      });
    }
  }, [status, flights, queryClient, load, onError]);
}
