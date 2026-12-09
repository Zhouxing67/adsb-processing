import { useCallback, useEffect, useMemo } from 'react';
import type { SetStateAction } from 'react';
import type { TableSortState } from '@/components/ui/workbench-shell';
import { persistTableMemory, readTableMemory, tableMemoryKey, useTableMemoryStore } from '@/state/workbench/tableMemory';
import type { TableMemory } from '@/state/workbench/tableMemory';

export function useTableMemory<F extends object, S extends string>(
  table: string, graph: string | null | undefined, defaultFilters: F, columns: readonly S[],
) {
  const key = graph ? tableMemoryKey(table, graph) : '';
  const defaults = useMemo<TableMemory>(() => ({
    filters: Object.fromEntries(Object.entries(defaultFilters)), page: 1, pageSize: 20, sort: { sortBy: null, sortDir: 'desc' },
  }), [defaultFilters]);
  const initial = useMemo(() => key ? readTableMemory(key, defaults, columns) : defaults, [key, defaults, columns]);
  const stored = useTableMemoryStore(state => state.entries[key]);
  const state = stored ?? initial;
  useEffect(() => { if (key) persistTableMemory(key, state); }, [key, state]);
  const update = useCallback((apply: (current: TableMemory) => TableMemory) => {
    if (key) useTableMemoryStore.getState().update(key, initial, apply);
  }, [key, initial]);
  const setFilters = useCallback((next: SetStateAction<F>) => update(current => ({
    ...current, filters: Object.fromEntries(Object.entries(typeof next === 'function' ? (next as (value: F) => F)(current.filters as F) : next)),
  })), [update]);
  const setPage = useCallback((next: SetStateAction<number>) => update(current => ({
    ...current, page: typeof next === 'function' ? next(current.page) : next,
  })), [update]);
  const setPageSize = useCallback((pageSize: number) => update(current => ({ ...current, pageSize })), [update]);
  const setSort = useCallback((next: SetStateAction<TableSortState<S>>) => update(current => ({
    ...current, sort: typeof next === 'function' ? next(current.sort as TableSortState<S>) : next,
  })), [update]);
  return { filters: state.filters as F, page: state.page, pageSize: state.pageSize,
    sort: state.sort as TableSortState<S>, setFilters, setPage, setPageSize, setSort };
}
