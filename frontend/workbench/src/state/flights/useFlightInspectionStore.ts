import { create } from 'zustand';

type Visibility = { trajectoryVisible?: boolean; pathVisible?: boolean };
/** Display controls only; table rows and Query geometries remain their own sources of truth. */
export const useFlightInspectionStore = create<{
  visible: boolean;
  toggleVisible(): void;
  active: boolean;
  currentKey: string | null;
  showAllPage: boolean;
  visibility: Record<string, Visibility>;
  start(key?: string): void;
  select(key: string | null): void;
  showAll(): void;
  updateVisibility(key: string, patch: Visibility): void;
  stop(): void;
}>(set => ({
  visible: true,
  toggleVisible: () => set(state => ({ visible: !state.visible })),
  active: false, currentKey: null, showAllPage: false, visibility: {},
  start: key => set({ visible: true, active: true, currentKey: key ?? null, showAllPage: false }),
  select: currentKey => set({ currentKey, showAllPage: false }),
  showAll: () => set({ showAllPage: true }),
  updateVisibility: (key, patch) => set(state => ({ visibility: {
    ...state.visibility, [key]: { ...state.visibility[key], ...patch },
  } })),
  stop: () => set({ visible: true, active: false, currentKey: null, showAllPage: false, visibility: {} }),
}));
