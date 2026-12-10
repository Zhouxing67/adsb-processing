import type { QueryClient } from '@tanstack/react-query';
import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import type { WorkbenchState } from './types';
import { matchIssuesOptions, workbenchGraphOptions, workbenchQueryKeys, workbenchStateOptions } from './workbenchQueries';

const selectFlightMode = (state: WorkbenchState) => state.flight_mode;
const selectStandClusters = (state: WorkbenchState) => state.stand_clusters ?? [];

export function useWorkbenchState() { return useQuery(workbenchStateOptions()).data ?? null; }
/** Running workbenches may predate graph_id on /state; /matches already supplies the identity. */
export function useWorkbenchGraph() {
  const state = useQuery(workbenchStateOptions());
  const identity = useQuery({ ...workbenchGraphOptions(), enabled: Boolean(state.data?.flight_mode && !state.data.graph_id) });
  return { graphId: state.data?.graph_id ?? identity.data?.graph_id,
    error: state.error ?? identity.error };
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
