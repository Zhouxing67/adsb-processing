import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { mapActions } from '@/state/map/mapActions';
import { selectMapCategory, useMapViewStore } from '@/state/flights/useMapViewStore';
import { selectObservation, useObservationStore } from '@/state/map/useObservationStore';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import { api } from '@/api/client';
import { useMapEntries } from '@/features/map/useMapEntries';
import { flightDetailOptions, flightQueryKeys } from '@/api/flightQueries';
import type { MatchStatus } from '@/api/types';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { showError } from '@/state/notifications/useStatusStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';

import { useMatchPolling } from './useMatchPolling';

export function useFlightSession() {
  const queryClient = useQueryClient();

  const currentKey = useFlightInspectionStore(store => store.currentKey);
  const supportKey = useObservationStore(store => store.supportKey);
  const observationKey = supportKey ?? currentKey;
  const [detailOpen, setDetailOpen] = useState(false);
  const detailKey = detailOpen ? currentKey : null;
  const flightMap = useMapViewStore(store => store.category === 'flights');
  const historySelection = useObservationStore(store => store.raw && store.selectedId !== null);
  useKeyboardShortcuts([shortcut('clearObservation', () => selectObservation(null, true))],
    { scope: 'editor', contexts: ['map'], enabled: flightMap && historySelection });
  useKeyboardShortcuts([shortcut('observationNumbers', () => useObservationStore.setState(state => ({ showNumbers: !state.showNumbers })))],
    { enabled: Boolean(observationKey), contexts: ['map', 'observations', 'support-observations'] });
  useEffect(() => {
    useObservationStore.setState({ raw: false, selectedId: null, targetIndex: null, busy: false, focusSequence: 0 });
  }, [observationKey, supportKey]);
  const detailRequestRef = useRef(0);
  useEffect(() => () => { detailRequestRef.current += 1; }, []);
  const [progress, setProgress] = useState<MatchStatus['progress'] | null>(null);
  const { refreshMatches } = useMapEntries();
  const [task, setTask] = useState<{ task_id: string; queued: string[] } | null>(null);
  const matchRun = task?.task_id ?? '';

  const submitMatches = useCallback(async (keys: string[], force: boolean) => {
    const result = await api.submitMatches(keys, force);
    setProgress(null);
    if (result.queued.length) setTask({ task_id: result.task_id, queued: result.queued });
  }, []);

  const openFlightDetail = useCallback(
    async (flightKey: string, onError?: (message: string) => void) => {
      const request = ++detailRequestRef.current;
      if (useFlightInspectionStore.getState().currentKey !== flightKey) {
        const existing = useMapLayerStore.getState().flightsLayer.entries.get(flightKey);
        mapActions.setFlight({ key: flightKey, value: existing ?? { label: flightKey, trajectoryVisible: true, pathVisible: true } });
        useFlightInspectionStore.getState().stop();
      }
      selectMapCategory('flights');
      useFlightInspectionStore.getState().select(flightKey);
      try {
        await queryClient.fetchQuery(flightDetailOptions(flightKey));
        if (request !== detailRequestRef.current || useFlightInspectionStore.getState().currentKey !== flightKey) return;
        setDetailOpen(true);
        navigateTo('observations');
      } catch (failure) {
        if (request !== detailRequestRef.current || useFlightInspectionStore.getState().currentKey !== flightKey) return;
        const message = failure instanceof Error ? failure.message : '详情加载失败';
        if (onError) onError(message);
        else showError(message);
      }
    },
    [queryClient],
  );

  const handleComplete = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.od() }),
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() }),
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.details() }),
      refreshMatches(task?.queued ?? []),
    ]);
  }, [queryClient, refreshMatches, task]);

  const handleStop = useCallback(() => {
    setTask(null);
  }, []);

  useMatchPolling({
    matchRun,
    onProgress: setProgress,
    onComplete: handleComplete,
    onStop: handleStop,
    onError: showError,
  });

  return {
    detailKey,
    openObservationDetail: () => setDetailOpen(true),
    closeFlightDetail: () => {
      detailRequestRef.current += 1;
      setDetailOpen(false);
      useObservationStore.setState({ raw: false, selectedId: null, targetIndex: null, focusSequence: 0 });
    },
    progress: matchRun ? progress : null,
    openFlightDetail,
    matchRun,
    tracking: Boolean(matchRun),
    submitMatches,
  };
}
