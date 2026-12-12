import { api } from '@/api/client';
import { setMatchIssueKeys } from '@/api/useWorkbenchQueries';
import { routeQueryKeys } from '@/api/routeQueries';
import type { QueryClient } from '@tanstack/react-query';
import { flightQueryKeys } from '@/api/flightQueries';

export interface MatchIssueInput { mode: 'add' | 'remove'; keys: string[]; reason?: string | null }
export async function updateMatchIssues(client: QueryClient, input: MatchIssueInput) {
  const result = input.mode === 'add'
    ? await api.addMatchIssues(input.keys, input.reason)
    : await api.removeMatchIssues(input.keys);
  setMatchIssueKeys(client, result.issue_flight_keys);
  await Promise.all([
    client.invalidateQueries({ queryKey: flightQueryKeys.catalogues() }),
    client.invalidateQueries({ queryKey: flightQueryKeys.details() }),
    client.invalidateQueries({ queryKey: routeQueryKeys.all }),
  ]);
  return result;
}
