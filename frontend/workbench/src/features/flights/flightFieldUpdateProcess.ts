import type { QueryClient } from '@tanstack/react-query';
import type { FlightFieldBatchResult } from '@/api/flightQueries';

export interface FlightFieldUpdateDefinition<Value> {
  label: string;
  normalize(value: Value): Value;
  updateOne(key: string, value: Value): Promise<unknown>;
  updateMany(keys: string[], value: Value): Promise<FlightFieldBatchResult>;
  refresh(client: QueryClient, completedKeys: string[], value?: Value): Promise<void>;
}
export interface FlightFieldUpdateRequest<Value> {
  mode: 'single' | 'batch';
  keys: string[];
  value: Value;
}
export interface FlightFieldUpdateResult {
  updated: number;
  completedKeys: string[];
  failedKeys: string[];
  refreshError: unknown | null;
}
export interface FlightFieldUpdateEffects<Value> {
  prepare?(request: FlightFieldUpdateRequest<Value>): ((result: FlightFieldUpdateResult) => void) | undefined;
  onPartialFailure?(result: FlightFieldUpdateResult): void;
}

export class FlightFieldUpdateFailure extends Error {
  readonly result: FlightFieldUpdateResult;
  constructor(message: string, result: FlightFieldUpdateResult, cause: unknown) {
    super(message, { cause });
    this.result = result;
  }
}

/** One lifecycle for field writes; only successfully committed keys reach UI effects and refresh. */
export async function executeFlightFieldUpdate<Value>(
  client: QueryClient,
  definition: FlightFieldUpdateDefinition<Value>,
  input: FlightFieldUpdateRequest<Value>,
  effects: FlightFieldUpdateEffects<Value> = {},
): Promise<FlightFieldUpdateResult> {
  const keys = [...new Set(input.keys)];
  if (!keys.length || (input.mode === 'single' && keys.length !== 1)) throw new Error('请选择要修改的航班');
  const request = { ...input, keys, value: definition.normalize(input.value) };
  const commit = effects.prepare?.(request);
  let write: FlightFieldBatchResult;
  if (request.mode === 'single') {
    try {
      await definition.updateOne(keys[0], request.value);
      write = { updated: 1, completedKeys: keys, failedError: null };
    } catch (failedError) {
      write = { updated: 0, completedKeys: [], failedError };
    }
  } else {
    write = await definition.updateMany(keys, request.value);
  }
  const completed = new Set(write.completedKeys);
  const result: FlightFieldUpdateResult = {
    updated: write.updated,
    completedKeys: keys.filter(key => completed.has(key)),
    failedKeys: keys.filter(key => !completed.has(key)),
    refreshError: null,
  };
  if (result.completedKeys.length) {
    // A post-commit failure must not make callers repeat a successful database write.
    try { commit?.(result); } catch (error) { result.refreshError = error; }
    if (write.failedError !== null) {
      try { effects.onPartialFailure?.(result); } catch (error) { result.refreshError ??= error; }
    }
    try { await definition.refresh(client, result.completedKeys, request.value); }
    catch (error) { result.refreshError ??= error; }
  }
  if (write.failedError !== null) {
    const reason = write.failedError instanceof Error ? write.failedError.message : `批量修改${definition.label}失败`;
    throw new FlightFieldUpdateFailure(result.updated > 0
      ? `已更新 ${result.updated} 条航班${definition.label}，剩余批次失败：${reason}` : reason, result, write.failedError);
  }
  return result;
}
