import { create } from 'zustand';

export type StemDetail = 'routes' | 'flights';

export const useStemMode = create<{
  active: boolean;
  detail: StemDetail | null;
}>(() => ({ active: false, detail: null }));

export function setStemMode(active: boolean) {
  useStemMode.setState({ active, detail: null });
}

export function showStemDetail(detail: StemDetail | null) {
  useStemMode.setState({ detail });
}
