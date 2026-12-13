import type { FocusRequest } from '@/state/map/mapLayerCollection';
import { create } from 'zustand';

export interface InspectionState<V> {
  fitVersion: number;
  fit(): void;
  focusRequest: FocusRequest | null;
  focus(key: string): void;
  visible: boolean;
  toggleVisible(): void;
  active: boolean;
  currentKey: string | null;
  showAllPage: boolean;
  visibility: Record<string, V>;
  start(key?: string): void;
  select(key: string | null): void;
  reconcile(key: string | null): void;
  showAll(): void;
  updateVisibility(key: string, patch: V): void;
  stop(): void;
}

export function createInspectionStore<V extends object>() {
  return create<InspectionState<V>>(set => ({
    fitVersion: 0,
    fit: () => set(state => ({ visible: true, showAllPage: true, focusRequest: null, fitVersion: state.fitVersion + 1 })),
    focusRequest: null,
    focus: key => set(state => ({ visible: true, focusRequest: { key, seq: (state.focusRequest?.seq ?? 0) + 1 } })),
    visible: true,
    toggleVisible: () => set(state => ({ visible: !state.visible })),
    active: false, currentKey: null, showAllPage: true, visibility: {},
    start: key => set(state => ({ visible: true, active: true, currentKey: key ?? state.currentKey, showAllPage: false })),
    select: currentKey => set({ currentKey, showAllPage: false }),
    reconcile: currentKey => set({ currentKey }),
    showAll: () => set({ showAllPage: true, focusRequest: null }),
    updateVisibility: (key, patch) => set(state => ({ visibility: {
      ...state.visibility, [key]: { ...state.visibility[key], ...patch },
    } })),
    stop: () => set({ visible: true, active: false, showAllPage: false }),
  }));
}
