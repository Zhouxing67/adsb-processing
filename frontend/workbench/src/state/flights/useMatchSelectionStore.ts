import { create } from 'zustand';

interface MatchSelectionState {
  matchSelection: Set<string>;
}

export const useMatchSelectionStore = create<MatchSelectionState>(() => ({
  matchSelection: new Set(),
}));

export const matchSelectionActions = {
  toggleMatch: ({ key, checked }: { key: string; checked: boolean }) => useMatchSelectionStore.setState(state => {
    if (checked === state.matchSelection.has(key)) return state;
    const next = new Set(state.matchSelection);
    if (checked) next.add(key);
    else next.delete(key);
    return { matchSelection: next };
  }),
  setSelection: (keys: string[]) => useMatchSelectionStore.setState({ matchSelection: new Set(keys) }),
  mergeSelection: (keys: string[]) => useMatchSelectionStore.setState(state => {
    let changed = false;
    const next = new Set(state.matchSelection);
    for (const key of keys) {
      if (!next.has(key)) {
        next.add(key);
        changed = true;
      }
    }
    return changed ? { matchSelection: next } : state;
  }),
  removeSelection: (keys: string[]) => useMatchSelectionStore.setState(state => {
    const removed = new Set(keys);
    let changed = false;
    const next = new Set<string>();
    for (const key of state.matchSelection) {
      if (removed.has(key)) changed = true;
      else next.add(key);
    }
    return changed ? { matchSelection: next } : state;
  }),
};
