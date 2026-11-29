import { useEffect, useMemo, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { MapFlightEntry, MatchStatus } from '@/api/types';
import { useWorkbench } from '@/app/WorkbenchContext';
import type { MapFlightInput } from '@/app/WorkbenchContext';
import { useMapLayerStore } from '@/app/useMapLayerStore';
import { runWithConcurrency } from '@/lib/async';
import { flightQueryKeys } from './flightQueries';

interface UseMatchPollingOptions {
  matchRun: string;
  onProgress(progress: MatchStatus['progress']): void;
  onComplete(): Promise<unknown>;
  onStop(): void;
  onError(message: string): void;
}

export function useMatchPolling({ matchRun, onProgress, onComplete, onStop, onError }: UseMatchPollingOptions) {
  const wb = useWorkbench();
  const mapFlights = useMapLayerStore(store => store.flightsLayer.entries);
  const mapFlightsRef = useRef<Map<string, MapFlightEntry>>(mapFlights);
  mapFlightsRef.current = mapFlights;
  const callbacksRef = useRef({ onProgress, onComplete, onStop, onError });
  callbacksRef.current = { onProgress, onComplete, onStop, onError };
  const processedAtRef = useRef(0);
  const errorAtRef = useRef(0);
  const consecutiveErrorsRef = useRef(0);
  const dispatch = wb.dispatch;
  const trackedKeys = useMemo(() => [...mapFlights.keys()].sort(), [mapFlights]);
  const statusParams = useMemo(
    () => ({ include_items: false, flight_key: trackedKeys.length ? trackedKeys : undefined }),
    [trackedKeys],
  );

  const statusQuery = useQuery({
    queryKey: flightQueryKeys.matchStatus(matchRun, statusParams),
    queryFn: ({ signal }) => api.matchStatus(statusParams, signal),
    enabled: Boolean(matchRun),
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchInterval: query =>
      matchRun && !query.state.data?.progress.complete && consecutiveErrorsRef.current < 3 ? 1000 : false,
  });

  useEffect(() => {
    processedAtRef.current = 0;
    errorAtRef.current = 0;
    consecutiveErrorsRef.current = 0;
  }, [matchRun]);

  useEffect(() => {
    if (!matchRun || !statusQuery.error || statusQuery.errorUpdatedAt === errorAtRef.current) return;
    errorAtRef.current = statusQuery.errorUpdatedAt;
    consecutiveErrorsRef.current += 1;
    const message = statusQuery.error instanceof Error ? statusQuery.error.message : '任务状态读取失败';
    if (consecutiveErrorsRef.current >= 3) {
      callbacksRef.current.onStop();
      callbacksRef.current.onError(`${message}（已停止轮询，请稍后重试）`);
    } else {
      callbacksRef.current.onError(message);
    }
  }, [matchRun, statusQuery.error, statusQuery.errorUpdatedAt]);

  useEffect(() => {
    const status = statusQuery.data;
    if (!matchRun || !status || statusQuery.dataUpdatedAt === processedAtRef.current) return;
    processedAtRef.current = statusQuery.dataUpdatedAt;
    const controller = new AbortController();

    void (async () => {
      callbacksRef.current.onProgress(status.progress);
      const latestResults = new Map(status.tasks.flatMap(task =>
        task.items.map(result => [result.flight_key, result] as const)));
      const changedKeys: string[] = [];
      for (const result of latestResults.values()) {
        const previous = mapFlightsRef.current.get(result.flight_key);
        if (!previous) continue;
        if (previous.geometry.match.status === result.status && previous.geometry.match.task_id === result.task_id) continue;
        changedKeys.push(result.flight_key);
      }

      const updatedEntries: Array<{ key: string; value: MapFlightInput }> = [];
      await runWithConcurrency(changedKeys, 5, async flightKey => {
        const geometry = await api.geometry(flightKey, controller.signal);
        if (controller.signal.aborted) return;
        const latest = mapFlightsRef.current.get(flightKey);
        if (latest) updatedEntries.push({ key: flightKey, value: { ...latest, geometry } });
      }, controller.signal);
      if (controller.signal.aborted) return;
      if (updatedEntries.length > 0) dispatch({ type: 'map-flights-batch', entries: updatedEntries });

      consecutiveErrorsRef.current = 0;
      if (status.progress.complete) {
        callbacksRef.current.onStop();
        await callbacksRef.current.onComplete();
      }
    })().catch(failure => {
      if (controller.signal.aborted) return;
      consecutiveErrorsRef.current += 1;
      const message = failure instanceof Error ? failure.message : '任务状态读取失败';
      if (consecutiveErrorsRef.current >= 3) {
        callbacksRef.current.onStop();
        callbacksRef.current.onError(`${message}（已停止轮询，请稍后重试）`);
      } else {
        callbacksRef.current.onError(message);
      }
    });

    return () => controller.abort();
  }, [dispatch, matchRun, statusQuery.data, statusQuery.dataUpdatedAt]);
}
