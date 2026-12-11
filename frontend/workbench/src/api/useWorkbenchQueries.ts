import type { QueryClient } from '@tanstack/react-query';
import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import type { WorkbenchState } from './types';
import { matchIssuesOptions, workbenchQueryKeys, workbenchStateOptions } from './workbenchQueries';

const selectFlightMode = (state: WorkbenchState) => state.flight_mode;
const selectStandClusters = (state: WorkbenchState) => state.stand_clusters ?? [];

export function useWorkbenchState() { return useQuery(workbenchStateOptions()).data ?? null; }
export function useWorkbenchGraph() {
  const state = useQuery(workbenchStateOptions());
  return { graphId: state.data?.graph_id, error: state.error };
}
export function useStandClusters() {
  return useQuery({ ...workbenchStateOptions(), select: selectStandClusters }).data;
}
export function useMatchIssues() {
  const flightMode = useQuery({ ...workbenchStateOptions(), select: selectFlightMode }).data;
  const query = useQuery({ ...matchIssuesOptions(), enabled: Boolean(flightMode) });
  const issueKeys = useMemo(() => new Set(query.data?.flight_keys ?? []), [query.data]);
  return { issueKeys, issuesLoaded: query.isSuccess };
}
export function setMatchIssueKeys(client: QueryClient, keys: string[]) {
  client.setQueryData(workbenchQueryKeys.issues(), { flight_keys: keys, count: keys.length });
}
