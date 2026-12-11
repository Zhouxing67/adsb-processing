import { create } from 'zustand';

interface StandAssignState {
  active: boolean;
  /** null = unset; '' = empty stand; non-empty string = graph stand ref */
  targetStand: string | null;
  boxSelectActive: boolean;
  viewLockedOnStand: boolean;
  /** null = inspect all flights on map; string[] = box-selected subset */
  scopedKeys: string[] | null;
  queuedKeys: Set<string>;
  /** Stand highlighted on the map while hovering stand pickers (independent of assign mode). */
  previewStand: string | null;
  open(): void;
  close(): void;
  setTargetStand(stand: string | null): void;
  setBoxSelectActive(enabled: boolean): void;
  setViewLockedOnStand(locked: boolean): void;
  setScopedKeys(keys: string[] | null): void;
  toggleQueued(key: string): void;
  setQueued(keys: Iterable<string>): void;
  clearQueued(): void;
  pruneRemovedKeys(removed: Iterable<string>): void;
  setPreviewStand(stand: string | null): void;
}

export const useStandAssignStore = create<StandAssignState>(set => ({
  active: false,
  targetStand: null,
  boxSelectActive: false,
  viewLockedOnStand: true,
  scopedKeys: null,
  queuedKeys: new Set(),
  previewStand: null,

  open: () =>
    set({
      active: true,
      viewLockedOnStand: true,
    }),

  close: () =>
    set({
      active: false,
      targetStand: null,
      boxSelectActive: false,
      scopedKeys: null,
      queuedKeys: new Set(),
    }),

  setTargetStand: stand => set({ targetStand: stand }),

  setBoxSelectActive: enabled => set({ boxSelectActive: enabled }),

  setViewLockedOnStand: locked => set({ viewLockedOnStand: locked }),

  setScopedKeys: keys =>
    set(state => {
      if (keys === null) return { scopedKeys: null };
      const allowed = new Set(keys);
      const nextQueued = new Set<string>();
      state.queuedKeys.forEach(key => {
        if (allowed.has(key)) nextQueued.add(key);
      });
      return { scopedKeys: keys, queuedKeys: nextQueued };
    }),

  toggleQueued: key =>
    set(state => {
      const next = new Set(state.queuedKeys);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return { queuedKeys: next };
    }),

  setQueued: keys => set({ queuedKeys: new Set(keys) }),

  clearQueued: () => set({ queuedKeys: new Set() }),

  pruneRemovedKeys: removed =>
    set(state => {
      const removedSet = new Set(removed);
      const nextQueued = new Set<string>();
      state.queuedKeys.forEach(key => {
        if (!removedSet.has(key)) nextQueued.add(key);
      });
      const nextScoped = state.scopedKeys
        ? state.scopedKeys.filter(key => !removedSet.has(key))
        : null;
      return {
        queuedKeys: nextQueued,
        scopedKeys: nextScoped && nextScoped.length > 0 ? nextScoped : null,
      };
    }),

  setPreviewStand: stand => set({ previewStand: stand || null }),
}));

export const standAssignActions = {
  open: () => useStandAssignStore.getState().open(),
  close: () => useStandAssignStore.getState().close(),
  setTargetStand: (stand: string | null) => useStandAssignStore.getState().setTargetStand(stand),
  setBoxSelectActive: (enabled: boolean) => useStandAssignStore.getState().setBoxSelectActive(enabled),
  setViewLockedOnStand: (locked: boolean) => useStandAssignStore.getState().setViewLockedOnStand(locked),
  setScopedKeys: (keys: string[] | null) => useStandAssignStore.getState().setScopedKeys(keys),
  toggleQueued: (key: string) => useStandAssignStore.getState().toggleQueued(key),
  setQueued: (keys: Iterable<string>) => useStandAssignStore.getState().setQueued(keys),
  clearQueued: () => useStandAssignStore.getState().clearQueued(),
  pruneRemovedKeys: (removed: Iterable<string>) => useStandAssignStore.getState().pruneRemovedKeys(removed),
  setPreviewStand: (stand: string | null) => useStandAssignStore.getState().setPreviewStand(stand),
};
