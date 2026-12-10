import { create } from 'zustand';

export const useRouteTableInspectionStore = create<{
  visible: boolean;
  toggleVisible(): void;
  active: boolean; currentRouteId: string | null; showAllPage: boolean; visibility: Record<string, boolean>;
  start(routeId?: string): void; select(routeId: string | null): void; showAll(): void;
  setVisible(routeId: string, visible: boolean): void; stop(): void;
}>(set => ({
  visible: true,
  toggleVisible: () => set(state => ({ visible: !state.visible })),
  active: false, currentRouteId: null, showAllPage: false, visibility: {},
  start: routeId => set({ visible: true, active: true, currentRouteId: routeId ?? null, showAllPage: false }),
  select: currentRouteId => set({ currentRouteId, showAllPage: false }),
  showAll: () => set({ showAllPage: true }),
  setVisible: (routeId, visible) => set(state => ({ visibility: { ...state.visibility, [routeId]: visible } })),
  stop: () => set({ visible: true, active: false, currentRouteId: null, showAllPage: false, visibility: {} }),
}));
