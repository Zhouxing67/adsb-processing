import { showStatus } from '@/state/notifications/useStatusStore';
import type { QueryKey } from '@tanstack/react-query';
import { hashKey, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef } from 'react';

export interface FilteredKeys { keys: string[]; count: number }
interface Options {
  queryKey: QueryKey;
  fetchKeys(signal: AbortSignal): Promise<FilteredKeys>;
  selected: Set<string>;
  unitLabel: string;
  measureWord?: string;
  revision?: number;
  refreshing?: boolean;
  scope?: string;
  clear(): void;
  merge(keys: string[]): void;
  remove(keys: string[]): void;
  onError(message: string): void;
}

// Multi-select order does not change the meaning of committed filters.
function canonicalFilters(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonicalFilters).sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b)));
  if (value && typeof value === 'object') return Object.fromEntries(
    Object.entries(value).map(([key, entry]) => [key, canonicalFilters(entry)]),
  );
  return value;
}

/** Keep table selection inside committed filters, independently of map layers. */
export function useFilteredSelection(options: Options) {
  const client = useQueryClient();
  const identity = hashKey([options.scope, ...options.queryKey.map(canonicalFilters)]);
  const validationKey = [...options.queryKey, 'validation', options.scope, options.revision ?? 0];
  const current = useRef({ options, identity, validationKey });
  current.current = { options, identity, validationKey };
  const committedIdentity = useRef(identity);
  const mounted = useRef(false);
  const sequence = useRef(0);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; sequence.current += 1; };
  }, []);
  useEffect(() => {
    if (committedIdentity.current === identity) return;
    committedIdentity.current = identity;
    sequence.current += 1;
    current.current.options.clear();
  }, [identity]);
  const query = useQuery({
    queryKey: validationKey,
    queryFn: ({ signal }) => options.fetchKeys(signal),
    enabled: options.selected.size > 0 && !options.refreshing,
    staleTime: Infinity,
    retry: false,
  });
  useEffect(() => {
    if (query.error) current.current.options.onError(`选择校验失败：${query.error.message}`);
  }, [query.error, query.errorUpdatedAt]);
  const validKeys = useMemo(() => new Set(query.data?.keys), [query.data?.keys]);
  const { selected, refreshing } = options;
  useEffect(() => {
    if (!query.isSuccess || query.isFetching || refreshing || committedIdentity.current !== identity) return;
    const removed = [...selected].filter(key => !validKeys.has(key));
    if (removed.length) current.current.options.remove(removed);
  }, [identity, selected, refreshing, validKeys, query.isSuccess, query.isFetching]);

  const getSelected = useCallback((): string[] | null => {
    const snapshot = current.current;
    const state = client.getQueryState<FilteredKeys>(snapshot.validationKey);
    if (snapshot.options.refreshing || committedIdentity.current !== snapshot.identity
      || !state || state.status !== 'success' || state.fetchStatus !== 'idle' || state.isInvalidated) {
      snapshot.options.onError(state?.status === 'error' ? '选择校验失败，请刷新重试' : '正在校验所选项');
      return null;
    }
    const valid = new Set(state.data?.keys);
    return [...snapshot.options.selected].filter(key => valid.has(key));
  }, [client]);

  const toggle = useCallback(async (checked: boolean) => {
    const snapshot = current.current;
    if (snapshot.options.refreshing) return;
    const request = ++sequence.current;
    const live = () => mounted.current && request === sequence.current && snapshot.identity === current.current.identity
      && hashKey(snapshot.validationKey) === hashKey(current.current.validationKey);
    try {
      const result = await client.fetchQuery({
        queryKey: snapshot.validationKey, queryFn: ({ signal }) => snapshot.options.fetchKeys(signal), staleTime: 0, retry: false,
      });
      if (!live()) return;
      (checked ? snapshot.options.merge : snapshot.options.remove)(result.keys);
      const measure = snapshot.options.measureWord ?? '条';
      showStatus(checked ? `已选择当前筛选的 ${result.count} ${measure}${snapshot.options.unitLabel}` : `已取消当前筛选的 ${result.count} ${measure}${snapshot.options.unitLabel}`);
    } catch (error) {
      if (live()) snapshot.options.onError(`选择校验失败：${error instanceof Error ? error.message : '选择失败'}`);
    }
  }, [client]);
  const invalidSelection = useMemo(() => {
    for (const key of selected) if (!validKeys.has(key)) return true;
    return false;
  }, [selected, validKeys]);
  const blocked = selected.size > 0 && (refreshing || query.isPending || query.isFetching || query.isError
    || committedIdentity.current !== identity || invalidSelection);
  const checked = validKeys.size > 0 && !blocked && validKeys.size === selected.size;
  return { checked, toggle, resultsDisabled: Boolean(refreshing), blocked: Boolean(blocked), getSelected };
}
