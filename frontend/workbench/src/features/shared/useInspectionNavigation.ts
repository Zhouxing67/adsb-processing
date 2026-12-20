import { useCallback, useEffect, useMemo, useRef } from 'react';
import type { StoreApi, UseBoundStore } from 'zustand';
import { selectMapCategory } from '@/state/flights/useMapViewStore';
import type { InspectionState } from '@/state/map/createInspectionStore';

interface NavigationOptions<V, Entry> {
  useStore: UseBoundStore<StoreApi<InspectionState<V>>>;
  category: 'flights' | 'routes';
  metadata: ReadonlyMap<string, unknown>;
  entries: Map<string, Entry>;
  loading: boolean;
  page: number;
  totalPages: number;
  setPage(page: number): void;
  openLayout(): void;
  focusLocked?(): boolean;
  scopedKeys?: readonly string[] | null;
}

export function inspectionMetadata<M extends { slot: number }>(
  table: Map<string, M> | null, manual: Map<string, M>, visibility: Record<string, Partial<M>>,
) {
  const ordered = table ?? [...manual].sort((a, b) => a[1].slot - b[1].slot);
  return new Map([...ordered].map(([key, meta]) => [key, { ...meta, ...visibility[key] }]));
}

export function useInspectionNavigation<V, Entry extends object>({
  useStore, category, metadata, entries, loading: fetching, page, totalPages, setPage, openLayout, focusLocked, scopedKeys,
}: NavigationOptions<V, Entry>) {
  const keys = useMemo(() => [...metadata.keys()], [metadata]);
  const navigationKeys = useMemo(() => {
    if (!scopedKeys) return keys;
    const allowed = new Set(scopedKeys);
    return keys.filter(key => allowed.has(key));
  }, [keys, scopedKeys]);
  const tableSource = useStore(state => state.active);
  const source = tableSource ? 'table' : 'manual';
  const currentKey = useStore(state => state.currentKey);
  const showAllPage = useStore(state => state.showAllPage);
  const visible = useStore(state => state.visible);
  const focusRequest = useStore(state => state.focusRequest);
  const fitVersion = useStore(state => state.fitVersion);
  const loading = tableSource && fetching;
  const currentIndex = keys.indexOf(currentKey ?? '');
  const isolatedKey = showAllPage ? null : currentKey;
  const focused = useRef<string | null>(null);
  const latest = useRef({ keys, loading });
  latest.current = { keys, loading };

  const focus = useCallback((key: string, reveal = true) => {
    if (reveal) {
      focused.current = key;
      selectMapCategory(category);
      useStore.setState({ visible: true });
    }
    if (!focusLocked?.()) useStore.getState().focus(key);
  }, [category, focusLocked, useStore]);

  useEffect(() => { focused.current = null; }, [source]);
  useEffect(() => {
    if (showAllPage || !currentKey) {
      focused.current = null;
      return;
    }
    if (!entries.has(currentKey) || focused.current === currentKey) return;
    focused.current = currentKey;
    // Late geometry must not reveal a hidden group or zoom into a page overview.
    if (visible) focus(currentKey, false);
  }, [currentKey, entries, focus, source, visible, showAllPage]);
  const lastRowPage = useRef<number | null>(null);
  useEffect(() => {
    if (loading) return;
    const landAtEnd = tableSource && lastRowPage.current === page;
    lastRowPage.current = null;
    if (currentIndex >= 0) return;
    const next = keys.at(landAtEnd ? -1 : 0) ?? null;
    if (next !== currentKey) useStore.getState().reconcile(next);
  }, [loading, keys, currentIndex, currentKey, useStore, tableSource, page]);

  const start = useCallback((key?: string) => {
    selectMapCategory(category);
    openLayout();
    useStore.getState().start(key);
  }, [category, openLayout, useStore]);
  const stop = () => {
    selectMapCategory(category);
    useStore.getState().stop();
    openLayout();
  };
  const select = useCallback((key: string) => {
    if (!latest.current.loading && latest.current.keys.includes(key)) useStore.getState().select(key);
  }, [useStore]);
  const step = (delta: -1 | 1) => {
    const navIndex = navigationKeys.indexOf(currentKey ?? '');
    const from = showAllPage ? -1 : navIndex;
    const key = navigationKeys[from < 0 ? (delta > 0 ? 0 : navigationKeys.length - 1) : from + delta];
    if (key) select(key);
  };
  const changePage = (delta: -1 | 1, landAtEnd = false) => {
    const target = page + delta;
    if (tableSource && !loading && target >= 1 && target <= totalPages) {
      lastRowPage.current = landAtEnd ? target : null;
      setPage(target);
    }
  };
  const projection = useMemo(() => {
    const visibleEntries = new Map([...entries].filter(([key, entry]) =>
      visible && (showAllPage || key === currentKey) && (!('visible' in entry) || entry.visible)));
    return { visibleEntries, entries, visible, focusRequest, fitVersion, source };
  }, [entries, visible, showAllPage, currentKey, focusRequest, fitVersion, source]);
  return { source, tableSource, active: keys.length > 0, keys, navigationKeys, currentKey, isolatedKey, currentIndex,
    showAllPage, entries, projection, focus, start, stop, select, step, changePage, loading,
    page: tableSource ? page : 0, totalPages: tableSource ? totalPages : 0,
    showAll: useStore.getState().showAll, updateVisibility: useStore.getState().updateVisibility } as const;
}

export type InspectionNavigation = Pick<ReturnType<typeof useInspectionNavigation>,
  'active' | 'tableSource' | 'keys' | 'navigationKeys' | 'isolatedKey' | 'loading' | 'page' | 'totalPages' |
  'step' | 'select' | 'showAll' | 'focus' | 'changePage'>;
