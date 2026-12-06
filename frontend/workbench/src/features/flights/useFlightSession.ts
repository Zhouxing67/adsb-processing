import { api } from '@/api/client';
import type { MapFlightEntry } from '@/api/types';
import { mapActions } from '@/state/map/mapActions';
import { showError } from '@/state/notifications/useStatusStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { runWithConcurrency } from '@/lib/async';
import { patchStoredFlightState, readStoredFlightState } from '@/state/flights/storage';
import { matchProgressActions } from '@/state/flights/useMatchProgressStore';
import { matchSelectionActions, useMatchSelectionStore } from '@/state/flights/useMatchSelectionStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { flightDetailOptions, flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import { useMatchPolling } from './useMatchPolling';

const MAX_PERSISTED_SELECTION = 5_000;

export function useFlightSession(enabled: boolean) {

  const queryClient = useQueryClient();

  const saved = useMemo(readStoredFlightState, []);
  const [detailKey, setDetailKey] = useState<string | null>(null);
  const detailRequestRef = useRef(0);
  useEffect(() => () => { detailRequestRef.current += 1; }, []);
  const submittedMatch = useRef(false);
  const [matchRun, setMatchRun] = useState('');
  const restoreCompleteRef = useRef(false);
  const userMutatedMapRef = useRef(false);

  useEffect(() => {
    const checkMutated = () => {
      if (!restoreCompleteRef.current && useMapLayerStore.getState().flightsLayer.entries.size > 0) {
        userMutatedMapRef.current = true;
      }
    };
    checkMutated();
    return useMapLayerStore.subscribe(checkMutated);
  }, []);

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

  useEffect(() => {
    if (!enabled) return;
    let timer: number | null = null;
    const persist = () => {
      if (!restoreCompleteRef.current) return;
      const displayed = [...useMapLayerStore.getState().flightsLayer.entries].map(([key, entry]) => ({
        key,
        label: entry.label,
        slot: entry.slot,
        trajectoryVisible: entry.trajectoryVisible,
        pathVisible: entry.pathVisible,
      }));
      const rawSelection = useMatchSelectionStore.getState().matchSelection;
      const matchSelection = rawSelection.size <= MAX_PERSISTED_SELECTION ? [...rawSelection] : [];
      patchStoredFlightState({ matchSelection, displayed });
    };
    const schedulePersist = () => {
      if (!restoreCompleteRef.current) return;
      if (timer !== null) window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        timer = null;
        persist();
      }, 200);
    };
    const flushPersist = () => {
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
        persist();
      }
    };
    const unsubMap = useMapLayerStore.subscribe((next, prev) => {
      if (next.flightsLayer.entries !== prev.flightsLayer.entries) schedulePersist();
    });
    const unsubSelection = useMatchSelectionStore.subscribe((next, prev) => {
      if (next.matchSelection !== prev.matchSelection) schedulePersist();
    });
    window.addEventListener('pagehide', flushPersist);
    window.addEventListener('beforeunload', flushPersist);
    return () => {
      unsubMap();
      unsubSelection();
      window.removeEventListener('pagehide', flushPersist);
      window.removeEventListener('beforeunload', flushPersist);
      flushPersist();
    };
  }, [enabled]);

  useEffect(() => {
    if (!enabled || restoreCompleteRef.current) return;
    const controller = new AbortController();

    void (async () => {
      const savedDisplayed = saved.displayed ?? [];
      const savedSelection = useMatchSelectionStore.getState().matchSelection;
      const hasSavedSelection = savedSelection.size > 0;
      if (hasSavedSelection || savedDisplayed.length > 0) {
        const savedKeys = [...new Set([...savedSelection, ...savedDisplayed.map(item => item.key)])];
        const selection = await queryClient.fetchQuery({
          queryKey: flightQueryKeys.existingKeys(savedKeys),
          queryFn: ({ signal }) => api.existingFlightKeys(savedKeys, signal),
          staleTime: 0,
        });
        const valid = new Set(selection.flight_keys);
        if (controller.signal.aborted) return;
        if (hasSavedSelection) {
          matchSelectionActions.removeSelection([...savedSelection].filter(key => !valid.has(key)));
        }

        const displayed = savedDisplayed.filter(item => valid.has(item.key));
        const restoredEntries: Array<{ key: string; value: MapFlightEntry }> = [];
        await runWithConcurrency(
          displayed,
          5,
          async item => {
            try {
              const geometry = await queryClient.fetchQuery(flightGeometryOptions(item.key));
              if (controller.signal.aborted) return;
              restoredEntries.push({
                key: item.key,
                value: {
                  geometry,
                  label: item.label || geometry.flight_id,
                  slot: item.slot,
                  trajectoryVisible: item.trajectoryVisible,
                  pathVisible: item.pathVisible,
                },
              });
            } catch {
              /* stale saved selection or aborted */
            }
          },
          controller.signal,
        );
        if (!controller.signal.aborted) {
          restoreCompleteRef.current = true;
          if (restoredEntries.length && !userMutatedMapRef.current) {
            mapActions.addFlights({ entries: restoredEntries });
          }
        }
      } else {
        restoreCompleteRef.current = true;
      }

    })().catch(failure => {
      if (controller.signal.aborted) return;
      restoreCompleteRef.current = true;
      if ((failure as Error).name !== 'AbortError') {
        showError(failure instanceof Error ? failure.message : '会话恢复失败');
      }
    });

    return () => controller.abort();
  }, [enabled, saved, queryClient]);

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

  const handleError = useCallback(
    (message: string) => {
      showError(message);
    },
    [],
  );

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
