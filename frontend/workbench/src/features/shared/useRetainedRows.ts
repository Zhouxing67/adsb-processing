import { useCallback, useMemo, useState } from 'react';

export interface RetainedAnchor<T> { item: T; index: number }
export interface DisplayRow<T> { item: T; retained: boolean; retentionLabel?: string }

export function mergeRetainedRows<T>(items: T[], anchors: RetainedAnchor<T>[], getKey: (item: T) => string): DisplayRow<T>[] {
  const rows: DisplayRow<T>[] = items.map(item => ({ item, retained: false }));
  const present = new Set(items.map(getKey));
  for (const anchor of anchors) {
    if (!present.has(getKey(anchor.item))) rows.splice(Math.min(anchor.index, rows.length), 0,
      { item: anchor.item, retained: true, retentionLabel: '暂留' });
  }
  return rows;
}

/** A successful refresh retains disappearing rows by default; callers only define the table scope. */
export function useRetainedRowAnchors<T>(scope: string, items: T[], getKey: (item: T) => string, ready: boolean) {
  const [state, setState] = useState<{ scope: string; items: T[] | null; entries: RetainedAnchor<T>[] }>(
    { scope, items: null, entries: [] });
  let current = state;
  if (state.scope !== scope || (ready && state.items !== items)) {
    const present = new Set(items.map(getKey));
    const previous = state.scope === scope && state.items
      ? mergeRetainedRows(state.items, state.entries, getKey) : [];
    current = { scope, items: ready ? items : null, entries: previous.flatMap(({ item }, index) =>
      present.has(getKey(item)) ? [] : [{ item, index }]) };
    setState(current);
  }
  const clear = useCallback(() => setState({ scope, items: null, entries: [] }), [scope]);
  return { entries: current.entries, items: !ready && current.items ? current.items : items, clear };
}

export function useRetainedRows<T>(items: T[], anchors: (RetainedAnchor<T> & { label: string })[], getKey: (item: T) => string): DisplayRow<T>[] {
  return useMemo(() => {
    const labels = new Map(anchors.map(anchor => [getKey(anchor.item), anchor.label]));
    return mergeRetainedRows(items, anchors, getKey).map(row => row.retained
      ? { ...row, retentionLabel: labels.get(getKey(row.item)) } : row);
  }, [items, anchors, getKey]);
}
