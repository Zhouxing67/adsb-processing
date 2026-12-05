import { runWithConcurrency } from '@/lib/async';

export interface MapBatchEntry<T> { key: string; value: T }
interface BatchOptions<TItem, TEntry> {
  items: TItem[];
  getKey(item: TItem): string;
  fetchEntry(item: TItem, signal: AbortSignal): Promise<TEntry>;
  fetchBatch?(items: TItem[], signal: AbortSignal): Promise<Array<MapBatchEntry<TEntry>>>;
  batchSize?: number;
  signal: AbortSignal;
  concurrency: number;
  onProgress?(done: number): void;
  onError?(error: unknown): void;
}
export async function loadMapBatch<TItem, TEntry>(options: BatchOptions<TItem, TEntry>) {
  const { items, signal, fetchBatch } = options;
  if (fetchBatch) {
    const chunkSize = Math.max(1, options.batchSize ?? 500);
    const entries: Array<MapBatchEntry<TEntry>> = [];
    let done = 0;
    let failed = 0;
    for (let start = 0; start < items.length; start += chunkSize) {
      if (signal.aborted) break;
      const chunk = items.slice(start, start + chunkSize);
      try {
        const loaded = await fetchBatch(chunk, signal);
        if (signal.aborted) break;
        entries.push(...loaded);
        failed += Math.max(0, chunk.length - loaded.length);
      } catch (error) {
        if (!signal.aborted) {
          failed += chunk.length;
          options.onError?.(error);
        }
      } finally {
        done += chunk.length;
        if (!signal.aborted) options.onProgress?.(done);
      }
    }
    return { entries: signal.aborted ? [] : entries, failed };
  }
  const results: Array<MapBatchEntry<TEntry> | null> = items.map(() => null);
  let done = 0;
  let failed = 0;
  await runWithConcurrency(items, options.concurrency, async (item, index) => {
    try {
      const value = await options.fetchEntry(item, signal);
      if (!signal.aborted) results[index] = { key: options.getKey(item), value };
    } catch (error) {
      if (!signal.aborted) { failed += 1; options.onError?.(error); }
    } finally {
      done += 1;
      if (!signal.aborted) options.onProgress?.(done);
    }
  }, signal);
  return { entries: signal.aborted ? [] : results.filter((entry): entry is MapBatchEntry<TEntry> => entry !== null), failed };
}

export interface PageStepResult<TItem> {
  items: TItem[];
  page: number;
}

/** Coordinates map page-stepping so filter/sort/pageSize changes or newer steps invalidate stale commits. */
export function createPageStepCoordinator<TItem>() {
  let epoch = 0;
  let scope = '';
  let activeController: AbortController | null = null;

  const invalidate = (nextScope?: string) => {
    if (nextScope !== undefined) scope = nextScope;
    epoch += 1;
    activeController?.abort();
    activeController = null;
  };

  const setScope = (nextScope: string) => {
    if (nextScope === scope) return;
    invalidate(nextScope);
  };

  const run = async (
    targetPage: number,
    fetchPage: (targetPage: number, signal: AbortSignal) => Promise<PageStepResult<TItem> | undefined>,
    commit: (result: PageStepResult<TItem>, signal: AbortSignal, isCurrent: () => boolean) => Promise<void>,
  ): Promise<boolean> => {
    const myEpoch = ++epoch;
    const myScope = scope;
    activeController?.abort();
    const controller = new AbortController();
    activeController = controller;
    const isCurrent = () => myEpoch === epoch && myScope === scope && !controller.signal.aborted;

    try {
      const result = await fetchPage(targetPage, controller.signal);
      if (!result || !isCurrent()) return false;
      await commit(result, controller.signal, isCurrent);
      return isCurrent();
    } finally {
      if (activeController === controller) {
        activeController = null;
      }
    }
  };

  return {
    setScope,
    invalidate,
    run,
    isActive: () => activeController !== null,
  };
}
