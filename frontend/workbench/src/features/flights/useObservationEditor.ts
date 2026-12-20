import { api } from '@/api/client';
import { invalidateAfterObservationUpdate } from '@/api/flightQueries';
import type { FlightDetail } from '@/api/types';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { selectObservation, useObservationStore } from '@/state/map/useObservationStore';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { previewObservationOrder, resolveObservationMoveAnchor } from '@/domain/observations';

type ObservationAction = { kind: 'delete'; id: string } | {
  kind: 'move'; id: string; anchor_id: string; placement: 'before' | 'after';
};

function isActiveObservation(key: string) {
  return (useObservationStore.getState().supportKey ?? useFlightInspectionStore.getState().currentKey) === key;
}

export function useObservationEditor(flightKey: string, current: FlightDetail | undefined) {
  const client = useQueryClient();
  const currentKey = useFlightInspectionStore(store => store.currentKey);
  const supportKey = useObservationStore(store => store.supportKey);
  const isCurrentFlight = (supportKey ?? currentKey) === flightKey;
  const selectedId = useObservationStore(store => store.selectedId);
  const storedTargetIndex = useObservationStore(store => store.targetIndex);
  const selected = isCurrentFlight ? selectedId : null;
  const editable = isCurrentFlight && current?.all_fields === false;
  const targetIndex = editable ? storedTargetIndex : null;
  useEffect(() => () => { useObservationStore.setState({ targetIndex: null }); }, [flightKey]);
  const observations = current?.observations ?? [];
  const originalIndex = observations.findIndex(row => row.observation_id === selected);
  const rows = previewObservationOrder(observations, selected, targetIndex);
  const dirty = rows !== observations;
  const setBusy = (busy: boolean) => {
    if (isActiveObservation(flightKey)) useObservationStore.setState({ busy });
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
      if (isActiveObservation(flightKey) && action.kind === 'delete') {
        useObservationStore.setState({ selectedId: null, targetIndex: null });
      }
      await refresh.mutateAsync().catch(() => undefined);
      if (isActiveObservation(flightKey)) useObservationStore.setState({ targetIndex: null });
    },
  });
  return {
    rows, selected, dirty, originalIndex, targetIndex, pending: mutation.isPending || refresh.isPending,
    moveTo: (index: number | null) => {
      if (!editable || !selected || mutation.isPending) return;
      const valid = index !== null && Number.isInteger(index) && index >= 0 && index < observations.length;
      useObservationStore.setState({ targetIndex: valid && index !== originalIndex ? index : null });
      mutation.reset();
    },
    refreshFailed: refresh.isError,
    retryRefresh: () => refresh.mutate(),
    error: mutation.error instanceof Error ? mutation.error.message
      : refresh.isError ? (mutation.isSuccess ? '已保存，刷新失败' : '刷新失败') : '',
    select: selectObservation,
    cancel: () => useObservationStore.setState({ targetIndex: null, focusRequest: null }),
    remove: (id: string) => {
      if (!editable || mutation.isPending) return;
      useObservationStore.setState({ targetIndex: null });
      selectObservation(id);
      mutation.mutate({ kind: 'delete', id });
    },
    commit: () => {
      if (!editable || !selected || !dirty || mutation.isPending) return;
      const anchor = resolveObservationMoveAnchor(rows, selected);
      if (!anchor) return;
      useObservationStore.setState({ focusRequest: null });
      mutation.mutate({ kind: 'move', id: selected, anchor_id: anchor.anchor_id,
        placement: anchor.placement });
    },
  };
}
