import { create } from 'zustand';

interface ObservationState {
  supportKey: string | null;
  raw: boolean;
  selectedId: string | null;
  targetIndex: number | null;
  busy: boolean;
  focusSequence: number;
  showNumbers: boolean;
}

export const useObservationStore = create<ObservationState>(() => ({
  supportKey: null, raw: false, selectedId: null, targetIndex: null, busy: false, focusSequence: 0, showNumbers: false,
}));

export function selectObservation(id: string | null, requestFocus = false) {
  const state = useObservationStore.getState();
  if (state.busy) return;
  useObservationStore.setState({
    selectedId: state.raw && state.selectedId === id ? null : id,
    targetIndex: state.selectedId === id ? state.targetIndex : null,
    focusSequence: state.focusSequence + Number(requestFocus),
  });
}

export function toggleObservationNumbers() {
  useObservationStore.setState(state => ({ showNumbers: !state.showNumbers }));
}
