import type { QueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import {
  invalidateAfterFlightFieldUpdate,
  invalidateStaleFlightOD,
} from '@/api/flightQueries';
import type { ODBackfillRequest, ODBackfillResult } from '@/api/types';

export const OD_BACKFILL_BATCH_LIMIT = 1000;

export interface ODBackfillExecutionOutcome {
  updated: number;
  preserved: number;
  invalidated: number;
  skipped: number;
  invalidatedKeys: string[];
  refreshError: unknown | null;
}

/**
 * Execute OD backfill in chunks and synchronize query caches strictly from backend execution results.
 * Refresh failures never mask write errors and never downgrade already-committed batches.
 */
export async function executeODBackfill(
  client: QueryClient,
  request: ODBackfillRequest,
  submitBatch: (body: ODBackfillRequest) => Promise<ODBackfillResult> = api.backfillOD,
  chunkSize = OD_BACKFILL_BATCH_LIMIT,
): Promise<ODBackfillExecutionOutcome> {
  const { field, targets } = request;
  let updated = 0;
  let preserved = 0;
  let invalidated = 0;
  let skipped = 0;
  const completedKeys: string[] = [];
  const invalidatedKeySet = new Set<string>();
  let writeError: unknown | null = null;

  for (let start = 0; start < targets.length; start += chunkSize) {
    const chunk = targets.slice(start, start + chunkSize);
    try {
      const result = await submitBatch({ field, targets: chunk });
      updated += result.updated;
      preserved += result.preserved;
      invalidated += result.invalidated;
      skipped += result.skipped;
      for (const key of result.invalidated_keys) {
        invalidatedKeySet.add(key);
      }
      if (result.updated > 0) {
        completedKeys.push(...chunk.map(item => item.flight_key));
      }
    } catch (error) {
      writeError = error;
      break;
    }
  }

  const invalidatedKeys = [...invalidatedKeySet];
  let refreshError: unknown | null = null;
  if (completedKeys.length > 0) {
    try {
      await invalidateAfterFlightFieldUpdate(client, completedKeys, {
        invalidatedMatchKeys: invalidatedKeys,
      });
    } catch (error) {
      refreshError = error;
    }
  } else if (writeError === null && skipped > 0) {
    try {
      await invalidateStaleFlightOD(
        client,
        targets.map(item => item.flight_key),
      );
    } catch (error) {
      refreshError = error;
    }
  }

  if (writeError !== null) {
    if (updated > 0) {
      throw new Error(
        `已回填 ${updated} 架次，保留匹配 ${preserved} 架次，待重新匹配 ${invalidated} 架次，剩余批次请刷新核对`,
        { cause: writeError },
      );
    }
    throw writeError;
  }

  return {
    updated,
    preserved,
    invalidated,
    skipped,
    invalidatedKeys,
    refreshError,
  };
}
