import { api } from '@/api/client';
import { invalidateAfterObservationUpdate } from '@/api/flightQueries';
import type { FlightDetail } from '@/api/types';
import { setObservationLocation, useObservationStore } from '@/state/map/useObservationStore';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

type ObservationAction = { kind: 'delete'; id: string } | {
  kind: 'move'; id: string; anchor_id: string; placement: 'before' | 'after';
};

export function useObservationEditor(flightKey: string, current: FlightDetail | undefined, splitView: boolean) {
  const client = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [targetIndex, setTargetIndex] = useState<number | null>(null);
  const observations = current?.observations ?? [];
  const originalIndex = observations.findIndex(row => row.observation_id === selected);
  const dirty = targetIndex !== null && targetIndex !== originalIndex;
  const rows = dirty ? [...observations] : observations;
  if (dirty) {
    const [point] = rows.splice(originalIndex, 1);
    rows.splice(targetIndex, 0, point);
  }
  const refresh = useMutation({ mutationFn: () => invalidateAfterObservationUpdate(client, flightKey) });
  const mutation = useMutation({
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
      if (action.kind === 'delete') {
        const deleted = current?.observations.find(row => row.observation_id === action.id);
        const location = useObservationStore.getState().location;
        if (deleted && location && location[0] === Number(deleted.latitude) && location[1] === Number(deleted.longitude)) {
          setObservationLocation({ value: null, preserveView: splitView });
        }
        setSelected(null);
      }
      setTargetIndex(null);
      await refresh.mutateAsync().catch(() => undefined);
    },
  });
  const select = (id: string) => {
    if (mutation.isPending) return;
    if (selected !== id) setTargetIndex(null);
    setSelected(id);
  };
  const move = (id: string, direction: -1 | 1) => {
    if (!current || mutation.isPending) return;
    const sourceIndex = observations.findIndex(row => row.observation_id === id);
    const index = selected === id ? targetIndex ?? sourceIndex : sourceIndex;
    const nextIndex = index + direction;
    if (nextIndex < 0 || nextIndex >= observations.length) return;
    setSelected(id);
    setTargetIndex(nextIndex === sourceIndex ? null : nextIndex);
    mutation.reset();
  };
  return {
    rows, selected, dirty, pending: mutation.isPending || refresh.isPending,
    refreshFailed: refresh.isError,
    retryRefresh: () => refresh.mutate(),
    error: mutation.error instanceof Error ? mutation.error.message
      : refresh.isError ? (mutation.isSuccess ? '已保存，刷新失败' : '刷新失败') : '',
    select, move,
    canMove: (id: string, direction: -1 | 1) => {
      const sourceIndex = observations.findIndex(row => row.observation_id === id);
      const index = selected === id ? targetIndex ?? sourceIndex : sourceIndex;
      return index + direction >= 0 && index + direction < observations.length;
    },
    cancel: () => setTargetIndex(null),
    remove: (id: string) => {
      if (mutation.isPending) return;
      setTargetIndex(null);
      setSelected(id);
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
