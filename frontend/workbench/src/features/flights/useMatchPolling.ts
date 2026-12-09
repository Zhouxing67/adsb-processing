import { api } from '@/api/client';
import type { MatchStatus } from '@/api/types';
import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { flightQueryKeys } from '@/api/flightQueries';

interface UseMatchPollingOptions {
  matchRun: string;
  onProgress(progress: MatchStatus['progress']): void;
  onComplete(): Promise<unknown>;
  onStop(): void;
  onError(message: string): void;
}

export function useMatchPolling({ matchRun, onProgress, onComplete, onStop, onError }: UseMatchPollingOptions) {
  const callbacksRef = useRef({ onProgress, onComplete, onStop, onError });
  callbacksRef.current = { onProgress, onComplete, onStop, onError };
  const processedAtRef = useRef(0);
  const errorAtRef = useRef(0);
  const consecutiveErrorsRef = useRef(0);
  const statusQuery = useQuery({
    queryKey: flightQueryKeys.matchStatus(matchRun),
    queryFn: ({ signal }) => api.matchStatus(signal),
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
    consecutiveErrorsRef.current = 0;
    callbacksRef.current.onProgress(status.progress);
    if (status.progress.complete) {
      if (status.progress.error) callbacksRef.current.onError(status.progress.error);
      callbacksRef.current.onStop();
      void callbacksRef.current.onComplete().catch(failure => {
        callbacksRef.current.onError(failure instanceof Error ? failure.message : '航班目录刷新失败');
      });
    }
  }, [matchRun, statusQuery.data, statusQuery.dataUpdatedAt]);
}
