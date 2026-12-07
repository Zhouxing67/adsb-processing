import { create } from 'zustand';

interface StandPreviewState {
  previewStand: string | null;
  setPreviewStand(stand: string | null): void;
}

export const useStandPreviewStore = create<StandPreviewState>(set => ({
  previewStand: null,
  setPreviewStand: stand => set({ previewStand: stand || null }),
}));

export const standPreviewActions = {
  setPreviewStand: (stand: string | null) => useStandPreviewStore.getState().setPreviewStand(stand),
};
