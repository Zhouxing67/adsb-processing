import { useStatusStore } from '@/state/notifications/useStatusStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { create } from 'zustand';

interface ObservationState {
  location: [number, number] | null;
  flightKey: string | null;
  selectedId: string | null;
  targetIndex: number | null;
  busy: boolean;
  focusSequence: number;
  showNumbers: boolean;
}

export const useObservationStore = create<ObservationState>(() => ({
  location: null, flightKey: null, selectedId: null, targetIndex: null, busy: false, focusSequence: 0, showNumbers: false,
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

export function setObservationLocation({ value, preserveView }: { value: [number, number] | null; preserveView?: boolean }) {
  useObservationStore.setState({ location: value });
  if (value && !preserveView) navigateTo('map');
  useStatusStore.getState().setStatus(value ? '已在地图中定位观测点' : '已清除地图定位点');
}
