import { hashKey, keepPreviousData, useQuery } from '@tanstack/react-query';
import { useCallback, useRef } from 'react';
import type { FlightCatalogueQuery } from '@/api/client';
import { flightCatalogueOptions } from '@/api/flightQueries';
import { usePageRecovery } from '@/features/shared/usePageRecovery';

interface SuccessfulPage {
  scope: string;
  params: FlightCatalogueQuery;
}

/** Keep navigation available after a failed page read, using the existing Query cache. */
export function useFlightCatalogue(
  params: FlightCatalogueQuery,
  onPageChange: (page: number) => void,
  { enabled = true }: { enabled?: boolean } = {},
) {
  const successfulPage = useRef<SuccessfulPage | null>(null);
  const scope = hashKey([{ ...params, page: undefined }]);
  const query = useQuery({ ...flightCatalogueOptions(params), enabled, placeholderData: keepPreviousData });
  const pageError = usePageRecovery(query.error, onPageChange);
  if (query.isSuccess && !query.isPlaceholderData) {
    successfulPage.current = { scope, params };
  }
  const previous = successfulPage.current?.scope === scope ? successfulPage.current : null;
  // A passive observer keeps the displayed successful page in Query, without refetching it.
  const navigation = useQuery({
    ...flightCatalogueOptions(previous?.params ?? params), enabled: false,
  });
  const fallback = query.isError && previous ? navigation.data : undefined;
  const { isError, refetch } = query;
  const changePage = useCallback((page: number) => {
    if (isError && page === (params.page ?? 1)) void refetch();
    else onPageChange(page);
  }, [onPageChange, params.page, isError, refetch]);
  return { ...query, data: query.data ?? fallback, pageError, changePage };
}
