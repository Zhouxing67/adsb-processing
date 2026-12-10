import { queryOptions } from '@tanstack/react-query';
import { api } from './client';

export const workbenchQueryKeys = {
  state: () => ['workbench', 'state'] as const,
  graphIdentity: () => ['workbench', 'graph-identity'] as const,
  issues: () => ['workbench', 'match-issues'] as const,
  graphCommands: () => ['workbench', 'graph-command'] as const,
};

export const workbenchStateOptions = () => queryOptions({
  queryKey: workbenchQueryKeys.state(),
  queryFn: ({ signal }) => api.state(signal),
  // Graph commands explicitly refresh this snapshot before accepting another edit.
  staleTime: Infinity,
});

export const matchIssuesOptions = () => queryOptions({
  queryKey: workbenchQueryKeys.issues(),
  queryFn: ({ signal }) => api.matchIssues(signal),
  staleTime: 30_000,
});


export const workbenchGraphOptions = () => queryOptions({
  queryKey: workbenchQueryKeys.graphIdentity(),
  queryFn: ({ signal }) => api.matchStatus(signal),
  staleTime: Infinity,
});
