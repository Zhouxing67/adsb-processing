import type { GraphPostInput, GraphPostPath, GraphPostResponse } from '@/api/client';
import { workbenchQueryKeys } from '@/api/workbenchQueries';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useIsMutating, useMutation, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef } from 'react';

import { executeGraphCommand } from './graphCommands';

export function useGraphCommands() {
  const client = useQueryClient();
  const previewRequest = useRef<AbortController | null>(null);
  const cancelGraphPreview = useCallback(() => {
    previewRequest.current?.abort();
    previewRequest.current = null;
  }, []);
  useEffect(() => {
    const unsubscribe = useEditorStore.subscribe((next, previous) => {
      if (next.tool !== previous.tool || next.graphConflictVersion !== previous.graphConflictVersion) cancelGraphPreview();
    });
    return () => { unsubscribe(); cancelGraphPreview(); };
  }, [cancelGraphPreview]);
  const { mutateAsync } = useMutation({
    mutationKey: workbenchQueryKeys.graphCommands(),
    mutationFn: ({ path, body, refreshAfter, signal }: {
      path: GraphPostPath; body: GraphPostInput<GraphPostPath>; refreshAfter: boolean; signal?: AbortSignal;
    }) => executeGraphCommand(client, path, body, refreshAfter, {
      status: value => showStatus(value),
      error: value => showError(value),
      unsaved: value => editorActions.markUnsaved(value),
      conflict: () => editorActions.cancelConflict(),
    }, signal),
  });
  const runGraphCommand = useCallback(<P extends GraphPostPath,>(path: P, body: GraphPostInput<P> = {} as GraphPostInput<P>) =>
    mutateAsync({ path, body, refreshAfter: true }) as Promise<GraphPostResponse<P> | null>, [mutateAsync]);
  const previewGraphCommand = useCallback(<P extends GraphPostPath,>(path: P, body: GraphPostInput<P> = {} as GraphPostInput<P>) => {
    cancelGraphPreview();
    const controller = new AbortController();
    previewRequest.current = controller;
    return mutateAsync({ path, body, refreshAfter: false, signal: controller.signal }).finally(() => {
      if (previewRequest.current === controller) previewRequest.current = null;
    }) as Promise<GraphPostResponse<P> | null>;
  }, [mutateAsync, cancelGraphPreview]);
  return { runGraphCommand, previewGraphCommand, cancelGraphPreview };
}

export function useGraphBusy() {
  return useIsMutating({ mutationKey: workbenchQueryKeys.graphCommands() }) > 0;
}
