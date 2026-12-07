import { api } from '@/api/client';
import { flightDetailOptions, flightQueryKeys } from '@/api/flightQueries';
import { matchProgressActions } from '@/state/flights/useMatchProgressStore';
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
  const submittedMatch = useRef(false);
  const [matchRun, setMatchRun] = useState('');

  const submitMatches = useCallback(async (keys: string[], force: boolean) => {
    const result = await api.submitMatches(keys, force);
    submittedMatch.current = true;
    setMatchRun(result.task_id);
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

  const matchStatusRestored = useRef(false);
  useEffect(() => {
    if (!enabled || matchStatusRestored.current || submittedMatch.current) return;
    const controller = new AbortController();
    void (async () => {
      const restoreStatusParams = { include_items: false };
      const status = await queryClient.fetchQuery({
        queryKey: flightQueryKeys.matchStatus('restore', restoreStatusParams),
        queryFn: ({ signal }) => api.matchStatus(restoreStatusParams, signal),
        staleTime: 0,
      });
      if (controller.signal.aborted || submittedMatch.current) return;
      matchStatusRestored.current = true;
      matchProgressActions.setProgress(status.progress);
      if (!status.progress.complete) {
        setMatchRun(status.tasks.at(-1)?.task_id || 'restored');
      }
    })().catch(failure => {
      if (!controller.signal.aborted && !submittedMatch.current) {
        showError(failure instanceof Error ? failure.message : '匹配状态恢复失败');
      }
    });
    return () => controller.abort();
  }, [enabled, queryClient]);

  const handleComplete = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() }),
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.details() }),
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.geometries() }),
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
    onProgress: matchProgressActions.setProgress,
    onComplete: handleComplete,
    onStop: handleStop,
    onError: handleError,
  });

  return {
    detailKey,
    openFlightDetail,
    matchRun,
    tracking: Boolean(matchRun),
    submitMatches,
  };
}
