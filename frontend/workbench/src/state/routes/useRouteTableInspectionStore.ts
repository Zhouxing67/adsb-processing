import type { FocusRequest } from '@/state/map/mapLayerCollection';
import { create } from 'zustand';

export const useRouteTableInspectionStore = create<{
  fitVersion: number;
  fit(): void;
  focusRequest: FocusRequest | null;
  focus(key: string): void;
  visible: boolean;
  toggleVisible(): void;
  active: boolean; currentRouteId: string | null; showAllPage: boolean; visibility: Record<string, boolean>;
  start(routeId?: string): void; select(routeId: string | null): void; showAll(): void;
  setVisible(routeId: string, visible: boolean): void; stop(): void;
}>(set => ({
  fitVersion: 0,
  fit: () => set(state => ({ visible: true, showAllPage: true, focusRequest: null, fitVersion: state.fitVersion + 1 })),
  focusRequest: null,
  focus: key => set(state => ({ visible: true, focusRequest: { key, seq: (state.focusRequest?.seq ?? 0) + 1 } })),
  visible: true,
  toggleVisible: () => set(state => ({ visible: !state.visible })),
  active: false, currentRouteId: null, showAllPage: true, visibility: {},
  start: routeId => set(state => ({ visible: true, active: true, currentRouteId: routeId ?? state.currentRouteId, showAllPage: false })),
  select: currentRouteId => set({ currentRouteId, showAllPage: false }),
  showAll: () => set({ showAllPage: true }),
  setVisible: (routeId, visible) => set(state => ({ visibility: { ...state.visibility, [routeId]: visible } })),
  stop: () => set({ visible: true, active: false, showAllPage: false }),
}));
