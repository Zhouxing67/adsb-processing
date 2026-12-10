import { create } from 'zustand';

/** Cursor only: the table controller owns the queue and all flight records. */
export const useFlightInspectionStore = create<{
  active: boolean;
  currentKey: string | null;
  start(key?: string): void;
  select(key: string | null): void;
  stop(): void;
}>(set => ({
  active: false, currentKey: null,
  start: key => set({ active: true, currentKey: key ?? null }),
  select: currentKey => set({ currentKey }),
  stop: () => set({ active: false }),
}));
