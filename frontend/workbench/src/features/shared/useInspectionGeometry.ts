import { useQuery, useQueryClient, type QueryKey, type UseQueryOptions } from '@tanstack/react-query';
import { useEffect } from 'react';
import { showError } from '@/state/notifications/useStatusStore';

interface GeometryKeys {
  geometry(key: string): QueryKey;
  inspectionPage(keys: string[]): QueryKey;
}

export function useInspectionGeometry<G, K extends QueryKey>(
  { keys, currentKey, currentIndex, showAllPage, loading }: {
    keys: string[]; currentKey: string | null; currentIndex: number; showAllPage: boolean; loading: boolean;
  },
  queryKeys: GeometryKeys,
  options: (key: string) => UseQueryOptions<G, Error, G, K>,
  load: (missing: string[], signal: AbortSignal) => Promise<unknown>,
) {
  const client = useQueryClient();
  const single = useQuery({
    ...options(currentKey ?? ''),
    enabled: !showAllPage && currentIndex >= 0 && !loading,
  });
  const batch = useQuery({
    queryKey: queryKeys.inspectionPage(keys),
    enabled: showAllPage && keys.length > 0 && !loading,
    queryFn: async ({ signal }) => {
      const missing = keys.filter(key => {
        const state = client.getQueryState(queryKeys.geometry(key));
        return !state?.data || state.isInvalidated;
      });
      if (missing.length) await load(missing, signal);
      return true;
    },
    staleTime: 0,
  });
  const { error, refetch } = showAllPage ? batch : single;
  useEffect(() => { if (error) showError(error.message); }, [error]);
  return { error, retry: () => void refetch() };
}
