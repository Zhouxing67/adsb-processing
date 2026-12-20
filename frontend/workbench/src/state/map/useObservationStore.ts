import { create } from 'zustand';

interface ObservationState {
  supportKey: string | null;
  raw: boolean;
  selectedId: string | null;
  targetIndex: number | null;
  busy: boolean;
  focusRequest: { source: 'table' | 'map' } | null;
  showNumbers: boolean;
}

export const useObservationStore = create<ObservationState>(() => ({
  supportKey: null, raw: false, selectedId: null, targetIndex: null, busy: false, focusRequest: null, showNumbers: false,
}));

export function selectObservation(id: string | null, source?: 'table' | 'map') {
  const state = useObservationStore.getState();
  if (state.busy) return;
  useObservationStore.setState({
    selectedId: state.raw && state.selectedId === id ? null : id,
    targetIndex: state.selectedId === id ? state.targetIndex : null,
    focusRequest: source ? { source } : null,
  });
}

export function toggleObservationNumbers() {
  useObservationStore.setState(state => ({ showNumbers: !state.showNumbers }));
}
