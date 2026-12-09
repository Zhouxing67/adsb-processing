import { create } from 'zustand';

export interface TableMemory {
  filters: Record<string, unknown>;
  page: number;
  pageSize: number;
  sort: { sortBy: string | null; sortDir: 'asc' | 'desc' };
}
const prefix = 'airport-workbench:table:v1:';
export const tableMemoryKey = (table: string, graph: string) => `${prefix}${table}:${encodeURIComponent(graph)}`;

export function readTableMemory(key: string, defaults: TableMemory, columns: readonly string[]): TableMemory {
  try {
    const stored = JSON.parse(localStorage.getItem(key) ?? 'null');
    if (!stored || typeof stored !== 'object') return defaults;
    const filters = { ...defaults.filters };
    for (const [name, original] of Object.entries(filters)) {
      const value: unknown = stored.filters?.[name];
      if (Array.isArray(original)) {
        if (Array.isArray(value) && value.every(item => typeof item === (name === 'clusterIds' ? 'number' : 'string'))) filters[name] = value;
      } else if (original === null) {
        if (value === null || (typeof value === 'number' && Number.isFinite(value) && value >= 0)) filters[name] = value;
      } else if (typeof value === typeof original && (typeof value !== 'number' || (Number.isFinite(value) && value >= 0))) filters[name] = value;
    }
    return {
      filters, page: 1,
      pageSize: [20, 50, 100].includes(stored.pageSize) ? stored.pageSize : defaults.pageSize,
      sort: {
        sortBy: columns.includes(stored.sort?.sortBy) ? stored.sort.sortBy : null,
        sortDir: stored.sort?.sortDir === 'asc' ? 'asc' : 'desc',
      },
    };
  } catch { return defaults; }
}

export function persistTableMemory(key: string, value: TableMemory) {
  try {
    const { filters, pageSize, sort } = value;
    localStorage.setItem(key, JSON.stringify({ filters, pageSize, sort }));
  } catch { /* Browsing remains available when storage is disabled. */ }
}

export const useTableMemoryStore = create<{
  entries: Record<string, TableMemory>;
  update(key: string, fallback: TableMemory, apply: (current: TableMemory) => TableMemory): void;
}>(set => ({
  entries: {},
  update: (key, fallback, apply) => set(state => ({ entries: {
    ...state.entries, [key]: apply(state.entries[key] ?? fallback),
  } })),
}));
