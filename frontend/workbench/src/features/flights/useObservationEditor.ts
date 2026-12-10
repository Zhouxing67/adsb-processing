import { api } from '@/api/client';
import { invalidateAfterObservationUpdate } from '@/api/flightQueries';
import type { FlightDetail } from '@/api/types';
import { selectObservation, setObservationLocation, useObservationStore } from '@/state/map/useObservationStore';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { previewObservationOrder } from '@/domain/observations';

type ObservationAction = { kind: 'delete'; id: string } | {
  kind: 'move'; id: string; anchor_id: string; placement: 'before' | 'after';
};

export function useObservationEditor(flightKey: string, current: FlightDetail | undefined, splitView: boolean) {
  const client = useQueryClient();
  const selected = useObservationStore(store => store.flightKey === flightKey ? store.selectedId : null);
  const targetIndex = useObservationStore(store => store.flightKey === flightKey ? store.targetIndex : null);
  useEffect(() => () => { useObservationStore.setState({ targetIndex: null }); }, [flightKey]);
  const observations = current?.observations ?? [];
  const originalIndex = observations.findIndex(row => row.observation_id === selected);
  const dirty = targetIndex !== null && targetIndex !== originalIndex;
  const rows = previewObservationOrder(observations, selected, targetIndex);
  const setBusy = (busy: boolean) => {
    if (useObservationStore.getState().flightKey === flightKey) useObservationStore.setState({ busy });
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
      if (useObservationStore.getState().flightKey === flightKey && action.kind === 'delete') {
        const deleted = current?.observations.find(row => row.observation_id === action.id);
        const location = useObservationStore.getState().location;
        if (deleted && location && location[0] === Number(deleted.latitude) && location[1] === Number(deleted.longitude)) {
          setObservationLocation({ value: null, preserveView: splitView });
        }
        useObservationStore.setState({ selectedId: null, targetIndex: null });
      }
      await refresh.mutateAsync().catch(() => undefined);
      if (useObservationStore.getState().flightKey === flightKey) useObservationStore.setState({ targetIndex: null });
    },
  });
  const move = (id: string, direction: -1 | 1) => {
    if (!current || mutation.isPending) return;
    const sourceIndex = observations.findIndex(row => row.observation_id === id);
    const index = selected === id ? targetIndex ?? sourceIndex : sourceIndex;
    const nextIndex = index + direction;
    if (nextIndex < 0 || nextIndex >= observations.length) return;
    useObservationStore.setState({ selectedId: id, targetIndex: nextIndex === sourceIndex ? null : nextIndex });
    mutation.reset();
  };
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
    select: selectObservation, move,
    canMove: (id: string, direction: -1 | 1) => {
      const sourceIndex = observations.findIndex(row => row.observation_id === id);
      const index = selected === id ? targetIndex ?? sourceIndex : sourceIndex;
      return index + direction >= 0 && index + direction < observations.length;
    },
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
