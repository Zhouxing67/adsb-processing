import { showStatus } from '@/state/notifications/useStatusStore';
import type { QueryKey } from '@tanstack/react-query';
import { hashKey, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';

export interface FilteredKeys { keys: string[]; count: number }
interface Options {
  queryKey: QueryKey;
  fetchKeys(signal: AbortSignal): Promise<FilteredKeys>;
  selected: Set<string>;
  allPageSelected: boolean;
  pageCount: number;
  total: number;
  unitLabel: string;
  merge(keys: string[]): void;
  remove(keys: string[]): void;
  onError(message: string): void;
}

/** Shared selection lifecycle; each feature keeps its filter and selection rules. */
export function useFilteredSelection(options: Options) {
  const client = useQueryClient();
  const identity = hashKey(options.queryKey);
  const current = useRef(options);
  current.current = options;
  const mounted = useRef(false);
  const sequence = useRef(0);
  const identityRef = useRef(identity);
  if (identityRef.current !== identity) { identityRef.current = identity; sequence.current += 1; }
  const [intent, setIntent] = useState<{ identity: string; request: number; checked: boolean } | null>(null);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; sequence.current += 1; };
  }, []);
  const query = useQuery({
    queryKey: options.queryKey,
    queryFn: ({ signal }) => options.fetchKeys(signal),
    enabled: options.allPageSelected && options.total > options.pageCount && options.selected.size >= options.total,
    staleTime: Infinity,
  });
  useEffect(() => {
    if (query.error) current.current.onError(query.error.message);
  }, [query.error]);
  const toggle = useCallback(async (checked: boolean) => {
    const snapshot = current.current;
    const requestIdentity = hashKey(snapshot.queryKey);
    const request = ++sequence.current;
    setIntent({ identity: requestIdentity, request, checked });
    const live = () => mounted.current && request === sequence.current && requestIdentity === identityRef.current;
    try {
      const result = await client.fetchQuery({
        queryKey: snapshot.queryKey, queryFn: ({ signal }) => snapshot.fetchKeys(signal), staleTime: 0,
      });
      if (!live()) return;
      (checked ? snapshot.merge : snapshot.remove)(result.keys);
      showStatus(checked ? `已选择当前筛选的 ${result.count} 条${snapshot.unitLabel}` : `已取消当前筛选的 ${result.count} 条${snapshot.unitLabel}`);
    } catch (error) {
      if (live()) snapshot.onError(error instanceof Error ? error.message : '选择失败');
    } finally {
      if (live()) setIntent(null);
    }
  }, [client]);
  const selected = options.allPageSelected && (
    options.total === options.pageCount ||
    Boolean(query.data?.keys.length && query.data.keys.every(key => options.selected.has(key)))
  );
  return { checked: intent?.identity === identity && intent.request === sequence.current ? intent.checked : selected, toggle };
}
