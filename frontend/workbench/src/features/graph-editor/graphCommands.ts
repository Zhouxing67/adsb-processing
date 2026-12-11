import type { GraphPostInput, GraphPostPath, GraphPostRequest, GraphPostResponse } from '@/api/client';
import { ApiError, api } from '@/api/client';
import { workbenchQueryKeys, workbenchStateOptions } from '@/api/workbenchQueries';
import type { QueryClient } from '@tanstack/react-query';

const runningClients = new WeakSet<QueryClient>();

export interface GraphCommandEffects {
  status(message: string): void;
  error(message: string): void;
  unsaved(value: boolean): void;
  conflict(): void;
}

// Cancelling a preview must also release its mutation while a shared state read is pending.
// The shared query itself stays alive for other observers.
function waitForCommand<T>(operation: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) return operation;
  return new Promise((resolve, reject) => {
    const abort = () => reject(signal.reason);
    signal.addEventListener('abort', abort, { once: true });
    const cleanup = () => signal.removeEventListener('abort', abort);
    operation.then(value => { cleanup(); resolve(value); }, error => { cleanup(); reject(error); });
    if (signal.aborted) { cleanup(); abort(); }
  });
}

async function refreshGraph(client: QueryClient) {
  await client.invalidateQueries({ queryKey: workbenchQueryKeys.state(), refetchType: 'none' });
  // Discard any read started before the command changed the graph.
  await client.cancelQueries({ queryKey: workbenchQueryKeys.state() });
  return client.fetchQuery(workbenchStateOptions());
}

/** Serialize mutating commands across hook instances and read revision from the current cache. */
export async function executeGraphCommand<P extends GraphPostPath>(
  client: QueryClient, path: P, body: GraphPostInput<P>, refreshAfter: boolean, effects: GraphCommandEffects, signal?: AbortSignal,
): Promise<GraphPostResponse<P> | null> {
  if (runningClients.has(client)) return null;
  if (refreshAfter) runningClients.add(client);
  try {
    if (signal?.aborted) return null;
    const state = await waitForCommand(client.fetchQuery(workbenchStateOptions()), signal);
    if (signal?.aborted) return null;
    const request = { ...body, expected_revision: body.expected_revision ?? state.revision } as GraphPostRequest<P>;
    const result = await waitForCommand(api.graphCommand(path, request, signal), signal);
    if (signal?.aborted) return null;
    const message = result && typeof result === 'object' && 'message' in result && typeof result.message === 'string'
      ? result.message : null;
    if (message) effects.status(message);
    if (refreshAfter) {
      effects.unsaved(path !== '/api/save' && path !== '/api/finish');
      if (path !== '/api/finish') {
        try { await refreshGraph(client); }
        catch (failure) {
          // The mutation succeeded. Do not invite a duplicate edit by reporting failure.
          effects.error(`操作已完成，但工作台刷新失败：${failure instanceof Error ? failure.message : '请稍后重试'}`);
        }
      }
    }
    return result;
  } catch (error) {
    if (signal?.aborted) return null;
    if (error instanceof ApiError && error.status === 409) {
      effects.conflict();
      effects.status('图已变更，操作已取消并刷新');
      try { await refreshGraph(client); }
      catch (failure) { effects.error(failure instanceof Error ? failure.message : '工作台加载失败'); }
    } else effects.error(error instanceof Error ? error.message : '操作失败');
    return null;
  } finally {
    if (refreshAfter) runningClients.delete(client);
  }
}
