import { create } from 'zustand';

type Visibility = { trajectoryVisible?: boolean; pathVisible?: boolean };
/** Display controls only; table rows and Query geometries remain their own sources of truth. */
export const useFlightInspectionStore = create<{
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
  active: false, currentKey: null, showAllPage: false, visibility: {},
  start: key => set({ active: true, currentKey: key ?? null, showAllPage: false }),
  select: currentKey => set({ currentKey, showAllPage: false }),
  showAll: () => set({ showAllPage: true }),
  updateVisibility: (key, patch) => set(state => ({ visibility: {
    ...state.visibility, [key]: { ...state.visibility[key], ...patch },
  } })),
  stop: () => set({ active: false, currentKey: null, showAllPage: false, visibility: {} }),
}));
