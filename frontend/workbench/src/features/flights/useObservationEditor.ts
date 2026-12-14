import { api } from '@/api/client';
import { invalidateAfterObservationUpdate } from '@/api/flightQueries';
import type { FlightDetail } from '@/api/types';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { selectObservation, useObservationStore } from '@/state/map/useObservationStore';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { previewObservationOrder } from '@/domain/observations';

type ObservationAction = { kind: 'delete'; id: string } | {
  kind: 'move'; id: string; anchor_id: string; placement: 'before' | 'after';
};

export function useObservationEditor(flightKey: string, current: FlightDetail | undefined) {
  const client = useQueryClient();
  const isCurrentFlight = useFlightInspectionStore(store => store.currentKey === flightKey);
  const selectedId = useObservationStore(store => store.selectedId);
  const storedTargetIndex = useObservationStore(store => store.targetIndex);
  const selected = isCurrentFlight ? selectedId : null;
  const targetIndex = isCurrentFlight ? storedTargetIndex : null;
  useEffect(() => () => { useObservationStore.setState({ targetIndex: null }); }, [flightKey]);
  const observations = current?.observations ?? [];
  const originalIndex = observations.findIndex(row => row.observation_id === selected);
  const dirty = targetIndex !== null && targetIndex !== originalIndex;
  const rows = previewObservationOrder(observations, selected, targetIndex);
  const setBusy = (busy: boolean) => {
    if (useFlightInspectionStore.getState().currentKey === flightKey) useObservationStore.setState({ busy });
  };
  const refresh = useMutation({
    mutationFn: () => invalidateAfterObservationUpdate(client, flightKey),
    onMutate: () => setBusy(true),
    onSettled: () => setBusy(false),
  });
  const mutation = useMutation({
    onMutate: () => setBusy(true),
    onSettled: () => setBusy(false),
    mutationFn: async (action: ObservationAction) => {
      refresh.reset();
      if (action.kind === 'delete') {
        await api.deleteObservation(flightKey, action.id);
      } else {
        await api.moveObservation(flightKey, action.id, {
          anchor_id: action.anchor_id, placement: action.placement,
        });
      }
    },
    onSuccess: async (_, action) => {
      if (useFlightInspectionStore.getState().currentKey === flightKey && action.kind === 'delete') {
        useObservationStore.setState({ selectedId: null, targetIndex: null });
      }
      await refresh.mutateAsync().catch(() => undefined);
      if (useFlightInspectionStore.getState().currentKey === flightKey) useObservationStore.setState({ targetIndex: null });
    },
  });
  return {
    rows, selected, dirty, originalIndex, targetIndex, pending: mutation.isPending || refresh.isPending,
    moveTo: (index: number) => {
      if (!selected || mutation.isPending || !Number.isInteger(index) || index < 0 || index >= observations.length) return;
      useObservationStore.setState({ targetIndex: index === originalIndex ? null : index });
      mutation.reset();
    },
    refreshFailed: refresh.isError,
    retryRefresh: () => refresh.mutate(),
    error: mutation.error instanceof Error ? mutation.error.message
      : refresh.isError ? (mutation.isSuccess ? '已保存，刷新失败' : '刷新失败') : '',
    select: selectObservation,
    cancel: () => useObservationStore.setState({ targetIndex: null }),
    remove: (id: string) => {
      if (mutation.isPending) return;
      useObservationStore.setState({ targetIndex: null });
      selectObservation(id);
      mutation.mutate({ kind: 'delete', id });
    },
    commit: () => {
      if (!selected || !dirty || mutation.isPending) return;
      const anchor = rows[targetIndex + 1] ?? rows[targetIndex - 1];
      mutation.mutate({ kind: 'move', id: selected, anchor_id: String(anchor.observation_id),
        placement: targetIndex + 1 < rows.length ? 'before' : 'after' });
    },
  };
}
