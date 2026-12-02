import { useStatusStore } from '@/state/notifications/useStatusStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { create } from 'zustand';

export const useObservationStore = create<{ location: [number, number] | null }>(() => ({ location: null }));
export function setObservationLocation({ value, preserveView }: { value: [number, number] | null; preserveView?: boolean }) {
  useObservationStore.setState({ location: value });
  if (value && !preserveView) navigateTo('map');
  useStatusStore.getState().setStatus(value ? '已在地图中定位观测点' : '已清除地图定位点');
}
