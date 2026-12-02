import type { GraphPostInput, GraphPostPath, GraphPostResponse } from '@/api/client';
import { workbenchQueryKeys } from '@/api/workbenchQueries';
import { editorActions } from '@/state/editor/useEditorStore';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useIsMutating, useMutation, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';

import { executeGraphCommand } from './graphCommands';

export function useGraphCommands() {
  const client = useQueryClient();
  const { mutateAsync } = useMutation({
    mutationKey: workbenchQueryKeys.graphCommands(),
    mutationFn: ({ path, body, refreshAfter }: {
      path: GraphPostPath; body: GraphPostInput<GraphPostPath>; refreshAfter: boolean;
    }) => executeGraphCommand(client, path, body, refreshAfter, {
      status: value => showStatus(value),
      error: value => showError(value),
      unsaved: value => editorActions.markUnsaved(value),
      conflict: () => editorActions.cancelConflict(),
    }),
  });
  const runGraphCommand = useCallback(<P extends GraphPostPath,>(path: P, body: GraphPostInput<P> = {} as GraphPostInput<P>) =>
    mutateAsync({ path, body, refreshAfter: true }) as Promise<GraphPostResponse<P> | null>, [mutateAsync]);
  const previewGraphCommand = useCallback(<P extends GraphPostPath,>(path: P, body: GraphPostInput<P> = {} as GraphPostInput<P>) =>
    mutateAsync({ path, body, refreshAfter: false }) as Promise<GraphPostResponse<P> | null>, [mutateAsync]);
  return { runGraphCommand, previewGraphCommand };
}

export function useGraphBusy() {
  return useIsMutating({ mutationKey: workbenchQueryKeys.graphCommands() }) > 0;
}
