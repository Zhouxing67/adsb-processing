import { showError } from '@/state/notifications/useStatusStore';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';
import type { MatchIssueInput } from './matchIssueMutation';
import { updateMatchIssues } from './matchIssueMutation';

export function useMatchIssueMutation() {
  const client = useQueryClient();
  const { mutateAsync, isPending } = useMutation({
    mutationFn: (input: MatchIssueInput) => updateMatchIssues(client, input),
    onError: failure => showError(failure instanceof Error ? failure.message : '异常归档操作失败'),
  });
  const updateIssues = useCallback(async (input: MatchIssueInput) => {
    try { return await mutateAsync(input); }
    catch { return null; } // The mutation reports errors for every entry point.
  }, [mutateAsync]);
  return { updateIssues, isPending };
}
