import type { FlightCatalogueQuery, MatchStatusQuery } from '@/api/client';

export const flightQueryKeys = {
  all: ['flights'] as const,
  catalogues: () => [...flightQueryKeys.all, 'catalogue'] as const,
  catalogue: (params: FlightCatalogueQuery) => [...flightQueryKeys.catalogues(), params] as const,
  matchStatus: (matchRun: string, params: MatchStatusQuery) =>
    [...flightQueryKeys.all, 'match-status', matchRun, params] as const,
};
