import { useCallback, useRef } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { clearError, showError, showStatus } from '@/state/notifications/useStatusStore';
import { executeFlightFieldUpdate, FlightFieldUpdateFailure } from './flightFieldUpdateProcess';
import type { FlightFieldUpdateDefinition, FlightFieldUpdateEffects, FlightFieldUpdateRequest, FlightFieldUpdateResult } from './flightFieldUpdateProcess';

interface ProcessOptions<Value> extends FlightFieldUpdateEffects<Value> {
  onError?(message: string): void;
  clearError?(): void;
  successMessage?(result: FlightFieldUpdateResult, request: FlightFieldUpdateRequest<Value>): string;
}

/** Editors close on resolution and keep their drafts on rejection, regardless of the edited field. */
export function useFlightFieldUpdateProcess<Value>(definition: FlightFieldUpdateDefinition<Value>, options: ProcessOptions<Value> = {}) {
  const client = useQueryClient();
  const busy = useRef(false);
  const mutation = useMutation({
    onMutate: () => (options.clearError ?? clearError)(),
    mutationFn: (request: FlightFieldUpdateRequest<Value>) => executeFlightFieldUpdate(client, definition, request, options),
    onSuccess: (result, request) => {
      if (!result.updated) {
        showStatus(`${definition.label}未变更`);
        if (result.refreshError) (options.onError ?? showError)('数据未变更，刷新失败');
        return;
      }
      showStatus(options.successMessage?.(result, request) ?? `已更新 ${result.updated} 架次航班${definition.label}`);
      if (result.refreshError) (options.onError ?? showError)(`${definition.label}已保存，刷新失败，请刷新重试`);
    },
    onError: error => {
      const message = error instanceof Error ? error.message : `${definition.label}保存失败`;
      const refresh = error instanceof FlightFieldUpdateFailure && error.result.refreshError
        ? '；已保存部分刷新失败，请刷新重试' : '';
      (options.onError ?? showError)(message + refresh);
    },
  });
  const mutate = mutation.mutateAsync;
  const run = useCallback(async (request: FlightFieldUpdateRequest<Value>) => {
    if (busy.current) throw new Error('正在保存，请稍候');
    busy.current = true;
    try { return await mutate(request); }
    finally { busy.current = false; }
  }, [mutate]);
  const saveOne = useCallback(async (key: string, value: Value) => {
    await run({ mode: 'single', keys: [key], value });
  }, [run]);
  const saveMany = useCallback(async (keys: string[], value: Value) => {
    return run({ mode: 'batch', keys, value });
  }, [run]);
  return { saveOne, saveMany, isPending: mutation.isPending, error: mutation.error };
}
