import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useCallback, useEffect, useRef, useState } from 'react';

import { loadMapBatch } from './mapBatch';

export const BULK_MAP_CONFIRM_THRESHOLD = 50;

export interface PendingBulkMapConfirm {
  count: number;
  unitLabel: string;
  onConfirm(): void;
}

type MapBatchCommit<T> = (entries: Array<{ key: string; value: T }>) => void;

interface UseMapBatchLoaderOptions<TItem, TEntry> {
  scope?: string;
  unitLabel: string;
  concurrency?: number;
  batchSize?: number;
  getKey(item: TItem): string;
  fetchEntry(item: TItem, signal: AbortSignal): Promise<TEntry>;
  fetchBatch?(items: TItem[], signal: AbortSignal): Promise<Array<{ key: string; value: TEntry }>>;
  onCommitAdd(entries: Array<{ key: string; value: TEntry }>): void;
  onError?(message: string): void;
}

export function useMapBatchLoader<TItem, TEntry>({
  scope,
  unitLabel,
  concurrency = 5,
  batchSize,
  getKey,
  fetchEntry,
  fetchBatch,
  onCommitAdd,
  onError,
}: UseMapBatchLoaderOptions<TItem, TEntry>) {
  const [addingProgress, setAddingProgress] = useState<{ done: number; total: number } | null>(null);
  const [confirmDialog, setConfirmDialog] = useState<PendingBulkMapConfirm | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);

  const callbacksRef = useRef({
    getKey,
    fetchEntry,
    fetchBatch,
    onCommitAdd,
    onError,
  });
  callbacksRef.current = { getKey, fetchEntry, fetchBatch, onCommitAdd, onError };

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setAddingProgress(null);
    setConfirmDialog(null);
    return () => {
      abortRef.current?.abort();
    };
  }, [scope]);

  const runBatch = useCallback(
    async (
      items: TItem[],
      commit?: MapBatchCommit<TEntry>,
    ): Promise<void> => {
      const stillValid = () => mountedRef.current;

      if (!stillValid()) return;
      if (items.length === 0) {
        showStatus(`没有可加入地图的${unitLabel}`);
        return;
      }

      const controller = new AbortController();
      abortRef.current?.abort();
      abortRef.current = controller;

      const callbacks = callbacksRef.current;
      setAddingProgress({ done: 0, total: items.length });
      try {
        const { entries, failed } = await loadMapBatch({
          items,
          signal: controller.signal,
          concurrency,
          batchSize,
          getKey: callbacks.getKey,
          fetchEntry: callbacks.fetchEntry,
          fetchBatch: callbacks.fetchBatch,
          onProgress: done => {
            if (mountedRef.current) setAddingProgress({ done, total: items.length });
          },
          onError: failure => {
            if (stillValid()) {
              callbacks.onError?.(failure instanceof Error ? failure.message : `批量加载${unitLabel}失败`);
            }
          },
        });
        if (!stillValid() || controller.signal.aborted) return;
        if (entries.length === 0) {
          if (failed > 0) {
            showError(`批量加载${unitLabel}失败（${failed} 条失败）`);
          }
          return;
        }
        (commit ?? callbacks.onCommitAdd)(entries);
        const suffix = failed > 0 ? `（${failed} 条加载失败）` : '';
        showStatus(`已将 ${entries.length} 条${unitLabel}批量加入地图${suffix}`);
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null;
          if (mountedRef.current) {
            setAddingProgress(null);
            if (controller.signal.aborted) {
              showStatus(`已取消加载${unitLabel}`);
            }
          }
        }
      }
    },
    [unitLabel, concurrency, batchSize],
  );

  const addItems = useCallback(
    (items: TItem[], commit?: MapBatchCommit<TEntry>) => {
      if (items.length === 0) return;
      if (items.length > BULK_MAP_CONFIRM_THRESHOLD) {
        setConfirmDialog({
          count: items.length,
          unitLabel,
          onConfirm: () => {
            setConfirmDialog(null);
            void runBatch(items, commit);
          },
        });
        return;
      }
      void runBatch(items, commit);
    },
    [unitLabel, runBatch],
  );

  const cancel = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setAddingProgress(null);
    showStatus(`已取消加载${unitLabel}`);
  }, [unitLabel]);

  return {
    addingProgress,
    confirmDialog,
    dismissConfirm: () => setConfirmDialog(null),
    addItems,
    cancel,
    loadItems: (items: TItem[]) => runBatch(items),
  };
}
