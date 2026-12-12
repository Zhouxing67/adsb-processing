export interface MapBatchEntry<T> { key: string; value: T }
interface BatchOptions<TItem, TEntry> {
  items: TItem[];
  fetchBatch(items: TItem[], signal: AbortSignal): Promise<Array<MapBatchEntry<TEntry>>>;
  batchSize?: number;
  signal: AbortSignal;
  onProgress?(done: number): void;
  onError?(error: unknown): void;
}
export async function loadMapBatch<TItem, TEntry>(options: BatchOptions<TItem, TEntry>) {
  const { items, signal, fetchBatch } = options;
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
