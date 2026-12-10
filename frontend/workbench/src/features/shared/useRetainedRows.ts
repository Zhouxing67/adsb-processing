import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

export interface RetainedAnchor<T> { item: T; index: number }
export interface DisplayRow<T> { item: T; retained: boolean; retentionLabel?: string }

/** Presentation anchors only. Updated records and filter membership belong to Query. */
export function useRetainedRowAnchors<T>(scope: string, items: T[], getKey: (item: T) => string) {
  const [state, setState] = useState<{ scope: string; entries: RetainedAnchor<T>[] }>({ scope, entries: [] });
  useEffect(() => { setState(current => current.scope === scope ? current : { scope, entries: [] }); }, [scope]);
  const entries = useMemo(() => state.scope === scope ? state.entries : [], [state, scope]);
  const live = useRef({ scope, items, getKey });
  live.current = { scope, items, getKey };
  const capture = useCallback((key: string) => {
    const snapshot = live.current;
    const index = snapshot.items.findIndex(item => snapshot.getKey(item) === key);
    const item = snapshot.items[index];
    return () => {
      if (item === undefined || snapshot.scope !== live.current.scope) return;
      setState(current => {
        const prior = current.scope === snapshot.scope ? current.entries : [];
        if (prior.some(entry => snapshot.getKey(entry.item) === key)) return current;
        return { scope: snapshot.scope, entries: [...prior, { item, index }].sort((a, b) => a.index - b.index) };
      });
    };
  }, []);
  const clear = useCallback(() => setState({ scope: live.current.scope, entries: [] }), []);
  const trackRows = (rows: DisplayRow<T>[]) => { live.current.items = rows.map(row => row.item); };
  return { entries, capture, clear, trackRows };
}

export function useRetainedRows<T>({ items, anchors, getKey, resolveItem, matchesFilter, retentionLabel }: {
  items: T[]; anchors: RetainedAnchor<T>[]; getKey(item: T): string;
  resolveItem(item: T, index: number): T;
  matchesFilter(item: T): boolean | undefined;
  retentionLabel(item: T, index: number): string;
}): DisplayRow<T>[] {
  return useMemo(() => {
    const rows = items.map(item => ({ item, retained: false } as DisplayRow<T>));
    const present = new Set(items.map(getKey));
    for (const [index, anchor] of anchors.entries()) {
      const item = resolveItem(anchor.item, index);
      if (present.has(getKey(item)) || matchesFilter(item) === true) continue;
      rows.splice(Math.min(anchor.index, rows.length), 0, { item, retained: true, retentionLabel: retentionLabel(item, index) });
    }
    return rows;
  }, [items, anchors, getKey, resolveItem, matchesFilter, retentionLabel]);
}
