import { create } from 'zustand';

interface ObservationState {
  flightKey: string | null;
  selectedId: string | null;
  targetIndex: number | null;
  busy: boolean;
  focusSequence: number;
  showNumbers: boolean;
}

export const useObservationStore = create<ObservationState>(() => ({
  flightKey: null, selectedId: null, targetIndex: null, busy: false, focusSequence: 0, showNumbers: false,
}));

export function selectObservation(id: string, focusTable = false) {
  const state = useObservationStore.getState();
  if (state.busy) return;
  useObservationStore.setState({
    selectedId: id,
    targetIndex: state.selectedId === id ? state.targetIndex : null,
    focusSequence: state.focusSequence + Number(focusTable),
  });
}
