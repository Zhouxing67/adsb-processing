import { create } from 'zustand';
import { readStoredFlightState } from '@/features/flights/storage';

export type MatchSelectionAction =
  | { type: 'toggle-match'; key: string; checked: boolean }
  | { type: 'set-match-selection'; keys: string[] }
  | { type: 'merge-match-selection'; keys: string[] }
  | { type: 'remove-match-selection'; keys: string[] }
  | { type: 'prune-match-selection'; keys: string[] };

const matchSelectionActionTypes = new Set<MatchSelectionAction['type']>([
  'toggle-match',
  'set-match-selection',
  'merge-match-selection',
  'remove-match-selection',
  'prune-match-selection',
]);

export function isMatchSelectionAction(action: { type: string }): action is MatchSelectionAction {
  return matchSelectionActionTypes.has(action.type as MatchSelectionAction['type']);
}

interface MatchSelectionState {
  matchSelection: Set<string>;
  dispatchMatchSelection(action: MatchSelectionAction): void;
}

export const useMatchSelectionStore = create<MatchSelectionState>(set => ({
  matchSelection: new Set(readStoredFlightState().matchSelection ?? []),
  dispatchMatchSelection: action => set(state => {
    switch (action.type) {
      case 'toggle-match': {
        const has = state.matchSelection.has(action.key);
        if (action.checked === has) return state;
        const next = new Set(state.matchSelection);
        if (action.checked) next.add(action.key);
        else next.delete(action.key);
        return { matchSelection: next };
      }
      case 'set-match-selection':
        return { matchSelection: new Set(action.keys) };
      case 'merge-match-selection': {
        let changed = false;
        const next = new Set(state.matchSelection);
        for (const key of action.keys) {
          if (!next.has(key)) {
            next.add(key);
            changed = true;
          }
        }
        return changed ? { matchSelection: next } : state;
      }
      case 'remove-match-selection': {
        const removed = new Set(action.keys);
        let changed = false;
        const next = new Set<string>();
        for (const key of state.matchSelection) {
          if (removed.has(key)) changed = true;
          else next.add(key);
        }
        return changed ? { matchSelection: next } : state;
      }
      case 'prune-match-selection': {
        const valid = new Set(action.keys);
        let changed = false;
        const next = new Set<string>();
        for (const key of state.matchSelection) {
          if (valid.has(key)) next.add(key);
          else changed = true;
        }
        return changed ? { matchSelection: next } : state;
      }
    }
  }),
}));
