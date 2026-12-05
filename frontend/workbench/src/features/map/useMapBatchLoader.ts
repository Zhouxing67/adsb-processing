import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { registerPageStepper } from '@/state/workbench/pageNavigation';
import { useCallback, useEffect, useRef, useState } from 'react';

import type { PageStepperKind } from '@/state/workbench/types';
import { createPageStepCoordinator, loadMapBatch } from './mapBatch';

export const BULK_MAP_CONFIRM_THRESHOLD = 50;

export interface PendingBulkMapConfirm {
  count: number;
  unitLabel: string;
  onConfirm(): void;
}

interface UseMapBatchLoaderOptions<TItem, TEntry> {
  kind?: PageStepperKind;
  scope?: string;
  /** Query scope (filters, sort, pageSize) that invalidates in-flight page-step commits without cancelling manual adds. */
  pageScope?: string;
  unitLabel: string;
  concurrency?: number;
  batchSize?: number;
  page?: number;
  totalPages?: number;
  getKey(item: TItem): string;
  fetchEntry(item: TItem, signal: AbortSignal): Promise<TEntry>;
  fetchBatch?(items: TItem[], signal: AbortSignal): Promise<Array<{ key: string; value: TEntry }>>;
  onCommitAdd(entries: Array<{ key: string; value: TEntry }>): void;
  onCommitReplace?(entries: Array<{ key: string; value: TEntry }>, pageNumber?: number): void;
  onCommitPage?(pageNumber: number): void;
  fetchPage?(targetPage: number, signal: AbortSignal): Promise<{ items: TItem[]; page: number }>;
  onError?(message: string): void;
}

interface RunBatchOptions {
  externalSignal?: AbortSignal;
  isCurrent?: () => boolean;
  onBeforeCommit?: () => void;
}

export function useMapBatchLoader<TItem, TEntry>({
  kind,
  scope,
  pageScope = '',
  unitLabel,
  concurrency = 5,
  batchSize,
  page = 1,
  totalPages = 0,
  getKey,
  fetchEntry,
  fetchBatch,
  onCommitAdd,
  onCommitReplace,
  onCommitPage,
  fetchPage,
  onError,
}: UseMapBatchLoaderOptions<TItem, TEntry>) {
  const [addingProgress, setAddingProgress] = useState<{ done: number; total: number } | null>(null);
  const [confirmDialog, setConfirmDialog] = useState<PendingBulkMapConfirm | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const pageStepRef = useRef<ReturnType<typeof createPageStepCoordinator<TItem>> | null>(null);
  if (!pageStepRef.current) {
    pageStepRef.current = createPageStepCoordinator<TItem>();
  }
  const mountedRef = useRef(true);

  const callbacksRef = useRef({
    getKey,
    fetchEntry,
    fetchBatch,
    onCommitAdd,
    onCommitReplace,
    onCommitPage,
    fetchPage,
    onError,
  });
  callbacksRef.current = { getKey, fetchEntry, fetchBatch, onCommitAdd, onCommitReplace, onCommitPage, fetchPage, onError };

  useEffect(() => {
    mountedRef.current = true;
    const coordinator = pageStepRef.current;
    return () => {
      mountedRef.current = false;
      abortRef.current?.abort();
      coordinator?.invalidate();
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

  useEffect(() => {
    pageStepRef.current?.setScope(pageScope);
  }, [pageScope]);

  const runBatch = useCallback(
    async (
      items: TItem[],
      mode: 'add' | 'replace',
      pageNumber?: number,
      options?: RunBatchOptions,
    ): Promise<void> => {
      const stillValid = () =>
        mountedRef.current &&
        !options?.externalSignal?.aborted &&
        (options?.isCurrent ? options.isCurrent() : true);

      if (!stillValid()) return;
      if (items.length === 0) {
        options?.onBeforeCommit?.();
        showStatus(`没有可加入地图的${unitLabel}`);
        return;
      }

      const controller = new AbortController();
      abortRef.current?.abort();
      abortRef.current = controller;

      const onExternalAbort = () => controller.abort();
      if (options?.externalSignal) {
        if (options.externalSignal.aborted) {
          controller.abort();
        } else {
          options.externalSignal.addEventListener('abort', onExternalAbort, { once: true });
        }
      }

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
        options?.onBeforeCommit?.();
        if (mode === 'replace') {
          callbacks.onCommitReplace?.(entries, pageNumber);
          const suffix = failed > 0 ? `（${failed} 条加载失败）` : '';
          showStatus(
            pageNumber
              ? `已将第 ${pageNumber} 页 ${entries.length} 条${unitLabel}替换到地图${suffix}`
              : `已将 ${entries.length} 条${unitLabel}替换到地图${suffix}`,
          );
        } else {
          callbacks.onCommitAdd(entries);
          const suffix = failed > 0 ? `（${failed} 条加载失败）` : '';
          showStatus(`已将 ${entries.length} 条${unitLabel}批量加入地图${suffix}`);
        }
      } finally {
        options?.externalSignal?.removeEventListener('abort', onExternalAbort);
        if (abortRef.current === controller) {
          abortRef.current = null;
          if (mountedRef.current) {
            setAddingProgress(null);
            if (controller.signal.aborted && !options?.externalSignal?.aborted) {
              showStatus(`已取消加载${unitLabel}`);
            }
          }
        }
      }
    },
    [unitLabel, concurrency, batchSize],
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
    pageStepRef.current?.invalidate();
    setAddingProgress(null);
    showStatus(`已取消加载${unitLabel}`);
  }, [unitLabel]);

  useEffect(() => {
    if (!kind) return;
    const handler = async (delta: -1 | 1) => {
      const coordinator = pageStepRef.current;
      if (!coordinator || coordinator.isActive()) return;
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
      try {
        await coordinator.run(
          targetPage,
          async (nextPage, signal) => callbacksRef.current.fetchPage?.(nextPage, signal),
          async (result, signal, isCurrent) => {
            if (!mountedRef.current || !isCurrent()) return;
            const resolvedPage = result.page || targetPage;
            await runBatch(result.items, 'replace', resolvedPage, {
              externalSignal: signal,
              isCurrent,
              onBeforeCommit: () => {
                if (mountedRef.current && isCurrent()) {
                  callbacksRef.current.onCommitPage?.(resolvedPage);
                }
              },
            });
          },
        );
      } catch (failure) {
        if (mountedRef.current && (failure as Error)?.name !== 'AbortError') {
          showError(failure instanceof Error ? failure.message : `翻页加载${unitLabel}失败`);
        }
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
