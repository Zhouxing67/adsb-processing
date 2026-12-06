import type { MatchStatus } from '@/api/types';
import { create } from 'zustand';

interface MatchProgressState {
  progress: MatchStatus['progress'] | null;
  setProgress(progress: MatchStatus['progress'] | null): void;
}

export const useMatchProgressStore = create<MatchProgressState>(set => ({
  progress: null,
  setProgress: progress => set({ progress }),
}));

export const matchProgressActions = {
  setProgress: (progress: MatchStatus['progress'] | null) =>
    useMatchProgressStore.getState().setProgress(progress),
};
