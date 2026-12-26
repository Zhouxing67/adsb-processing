import { create } from 'zustand';

export type OverlayMode = 'stem' | 'link' | 'shared' | 'candidate';
export interface OverlayTarget {
  graph: string;
  id: string;
  mode: OverlayMode;
  junction: boolean;
}

export const usePathOverlay = create<{ target: OverlayTarget | null }>(() => ({ target: null }));

export function setPathOverlay(target: OverlayTarget | null) {
  usePathOverlay.setState({ target });
}
