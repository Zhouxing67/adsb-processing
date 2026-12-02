import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { registerPageStepper } from '@/state/workbench/pageNavigation';
import { useCallback, useEffect, useRef, useState } from 'react';

import type { PageStepperKind } from '@/state/workbench/types';
import { loadMapBatch } from './mapBatch';

export const BULK_MAP_CONFIRM_THRESHOLD = 50;

export interface PendingBulkMapConfirm {
  count: number;
  unitLabel: string;
  onConfirm(): void;
}

interface UseMapBatchLoaderOptions<TItem, TEntry> {
  kind?: PageStepperKind;
  scope?: string;
  unitLabel: string;
  concurrency?: number;
  page?: number;
  totalPages?: number;
  getKey(item: TItem): string;
  fetchEntry(item: TItem, signal: AbortSignal): Promise<TEntry>;
  onCommitAdd(entries: Array<{ key: string; value: TEntry }>): void;
  onCommitReplace?(entries: Array<{ key: string; value: TEntry }>, pageNumber?: number): void;
  fetchPage?(targetPage: number): Promise<{ items: TItem[]; page: number }>;
  onError?(message: string): void;
}

export function useMapBatchLoader<TItem, TEntry>({
  kind,
  scope,
  unitLabel,
  concurrency = 5,
  page = 1,
  totalPages = 0,
  getKey,
  fetchEntry,
  onCommitAdd,
  onCommitReplace,
  fetchPage,
  onError,
}: UseMapBatchLoaderOptions<TItem, TEntry>) {

  const [addingProgress, setAddingProgress] = useState<{ done: number; total: number } | null>(null);
  const [confirmDialog, setConfirmDialog] = useState<PendingBulkMapConfirm | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const pageSteppingRef = useRef(false);
  const mountedRef = useRef(true);

  const callbacksRef = useRef({
    getKey,
    fetchEntry,
    onCommitAdd,
    onCommitReplace,
    fetchPage,
    onError,
  });
  callbacksRef.current = { getKey, fetchEntry, onCommitAdd, onCommitReplace, fetchPage, onError };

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
    return () => { abortRef.current?.abort(); };
  }, [scope]);

  const runBatch = useCallback(
    async (
      items: TItem[],
      mode: 'add' | 'replace',
      pageNumber?: number,
    ): Promise<void> => {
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
          items, signal: controller.signal, concurrency,
          getKey: callbacks.getKey, fetchEntry: callbacks.fetchEntry,
          onProgress: done => { if (mountedRef.current) setAddingProgress({ done, total: items.length }); },
          onError: failure => {
            if (mountedRef.current) callbacks.onError?.(failure instanceof Error ? failure.message : `批量加载${unitLabel}失败`);
          },
        });
        if (!mountedRef.current || controller.signal.aborted) return;
        if (entries.length === 0) {
          if (failed > 0) {
            showError(`批量加载${unitLabel}失败（${failed} 条失败）`);
          }
          return;
        }
        if (mode === 'replace') {
          callbacks.onCommitReplace?.(entries, pageNumber);
          const suffix = failed > 0 ? `（${failed} 条加载失败）` : '';
          showStatus(pageNumber
              ? `已将第 ${pageNumber} 页 ${entries.length} 条${unitLabel}替换到地图${suffix}`
              : `已将 ${entries.length} 条${unitLabel}替换到地图${suffix}`);
        } else {
          callbacks.onCommitAdd(entries);
          const suffix = failed > 0 ? `（${failed} 条加载失败）` : '';
          showStatus(`已将 ${entries.length} 条${unitLabel}批量加入地图${suffix}`);
        }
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
    [unitLabel, concurrency],
  );

  const addItems = useCallback(
    (items: TItem[]) => {
      if (items.length === 0) return;
      if (items.length > BULK_MAP_CONFIRM_THRESHOLD) {
        setConfirmDialog({
          count: items.length,
          unitLabel,
          onConfirm: () => {
            setConfirmDialog(null);
            void runBatch(items, 'add');
          },
        });
        return;
      }
      void runBatch(items, 'add');
    },
    [unitLabel, runBatch],
  );

  const replaceItems = useCallback(
    (items: TItem[], pageNumber?: number) => runBatch(items, 'replace', pageNumber),
    [runBatch],
  );

  const cancel = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setAddingProgress(null);
    showStatus(`已取消加载${unitLabel}`);
  }, [unitLabel]);

  useEffect(() => {
    if (!kind) return;
    const handler = async (delta: -1 | 1) => {
      if (pageSteppingRef.current) return;
      if (totalPages <= 0) return;
      const targetPage = page + delta;
      if (targetPage < 1) {
        showStatus(`已是第一页${unitLabel}`);
        return;
      }
      if (targetPage > totalPages) {
        showStatus(`已是最后一页${unitLabel}`);
        return;
      }
      pageSteppingRef.current = true;
      try {
        const result = await callbacksRef.current.fetchPage?.(targetPage);
        if (!result) return;
        if (!mountedRef.current) return;
        await runBatch(result.items, 'replace', result.page || targetPage);
      } catch (failure) {
        if (mountedRef.current) {
          showError(failure instanceof Error ? failure.message : `翻页加载${unitLabel}失败`);
        }
      } finally {
        pageSteppingRef.current = false;
      }
    };
    const unregister = registerPageStepper(kind, handler);
    return () => unregister();
  }, [kind, unitLabel, page, totalPages, runBatch]);

  return {
    addingProgress,
    confirmDialog,
    dismissConfirm: () => setConfirmDialog(null),
    addItems,
    replaceItems,
    cancel,
    loadItems: (items: TItem[]) => runBatch(items, 'add'),
  };
}
