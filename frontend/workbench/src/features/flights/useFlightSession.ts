import { api } from '@/api/client';
import { flightDetailOptions, flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import type { MatchStatus } from '@/api/types';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { showError } from '@/state/notifications/useStatusStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';

import { useMatchPolling } from './useMatchPolling';

export function useFlightSession(enabled: boolean) {
  const queryClient = useQueryClient();

  const [detailKey, setDetailKey] = useState<string | null>(null);
  const detailRequestRef = useRef(0);
  useEffect(() => () => { detailRequestRef.current += 1; }, []);
  const [progress, setProgress] = useState<MatchStatus['progress'] | null>(null);
  const [matchRun, setMatchRun] = useState('');

  const submitMatches = useCallback(async (keys: string[], force: boolean) => {
    const result = await api.submitMatches(keys, force);
    setProgress(null);
    if (result.queued_count > 0) setMatchRun(result.task_id);
  }, []);

  const openFlightDetail = useCallback(
    async (flightKey: string, onError?: (message: string) => void) => {
      const request = ++detailRequestRef.current;
      try {
        await queryClient.fetchQuery(flightDetailOptions(flightKey));
        if (request !== detailRequestRef.current) return;
        setDetailKey(flightKey);
        navigateTo('observations');
      } catch (failure) {
        if (request !== detailRequestRef.current) return;
        const message = failure instanceof Error ? failure.message : '详情加载失败';
        if (onError) onError(message);
        else showError(message);
      }
    },
    [queryClient],
  );

  const handleComplete = useCallback(async () => {
    const mappedKeys = [...useMapLayerStore.getState().flightsLayer.entries.keys()];
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() }),
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.details() }),
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.geometries() }),
      ...mappedKeys.map(key => queryClient.fetchQuery({ ...flightGeometryOptions(key), staleTime: 0 })),
    ]);
  }, [queryClient]);

  const handleStop = useCallback(() => {
    setMatchRun('');
  }, []);

  const handleError = useCallback((message: string) => {
    showError(message);
  }, []);

  useMatchPolling({
    matchRun: enabled ? matchRun : '',
    onProgress: setProgress,
    onComplete: handleComplete,
    onStop: handleStop,
    onError: handleError,
  });

  return {
    detailKey,
    progress: matchRun ? progress : null,
    openFlightDetail,
    matchRun,
    tracking: Boolean(matchRun),
    submitMatches,
  };
}
