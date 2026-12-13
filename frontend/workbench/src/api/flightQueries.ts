import { routeQueryKeys } from './routeQueries';
import type { FlightCatalogueQuery, FlightSelectionQuery } from '@/api/client';
import { api } from '@/api/client';
import type { FlightCatalogue, FlightDetail, FlightGeometry } from '@/api/types';
import type { QueryClient } from '@tanstack/react-query';
import { queryOptions } from '@tanstack/react-query';

export const flightQueryKeys = {
  all: ['flights'] as const,
  standRecommendations: (key: string) => [...flightQueryKeys.all, 'stand-recommendations', key] as const,
  od: () => [...flightQueryKeys.all, 'od'] as const,
  catalogues: () => [...flightQueryKeys.all, 'catalogue'] as const,
  catalogue: (params: FlightCatalogueQuery) => [...flightQueryKeys.catalogues(), params] as const,
  details: () => [...flightQueryKeys.all, 'detail'] as const,
  detail: (key: string, allFields: boolean) =>
    [...flightQueryKeys.details(), key, allFields] as const,
  filteredSelection: (params: FlightSelectionQuery) => [...flightQueryKeys.catalogues(), 'filtered-selection', params] as const,
  geometries: () => [...flightQueryKeys.all, 'geometry'] as const,
  inspectionPage: (keys: string[]) => [...flightQueryKeys.geometries(), 'page', keys] as const,
  geometry: (key: string) => [...flightQueryKeys.geometries(), key] as const,
  matchStatus: (matchRun: string) =>
    [...flightQueryKeys.all, 'match-status', matchRun] as const,
};

export function flightCatalogueOptions(params: FlightCatalogueQuery) {
  return queryOptions({
    queryKey: flightQueryKeys.catalogue(params),
    queryFn: ({ signal }) => api.catalogue(params, signal),
  });
}

export function flightDetailOptions(key: string, allFields = false) {
  return queryOptions({
    queryKey: flightQueryKeys.detail(key, allFields),
    queryFn: ({ signal }) => api.detail(key, allFields, signal),
    staleTime: 30_000,
  });
}

export function flightGeometryOptions(key: string) {
  return queryOptions({
    queryKey: flightQueryKeys.geometry(key),
    queryFn: ({ signal }) => api.geometry(key, signal),
    staleTime: 5 * 60_000,
  });
}

const BATCH_STAND_UPDATE_LIMIT = 5000;

export interface FlightFieldBatchResult {
  updated: number;
  completedKeys: string[];
  failedError: unknown | null;
}

/** Clear stale matched paths in the single TanStack Query geometry cache while preserving raw trajectories. */
function invalidateCachedFlightMatches(queryClient: QueryClient, flightKeys: string[]) {
  for (const key of flightKeys) {
    queryClient.setQueryData<FlightGeometry>(flightQueryKeys.geometry(key), existing => {
      if (!existing) return existing;
      if (!existing.path && existing.match.status === 'unmatched') return existing;
      return {
        ...existing,
        path: null,
        match: {
          ...existing.match,
          status: 'unmatched',
          error: null,
          error_kind: null,
          failure_type: null,
          diagnostics: null,
          has_path: false,
          task_id: null,
        },
      };
    });
  }
}

export function flightODOptions(key: string) {
  return queryOptions({
    queryKey: [...flightQueryKeys.od(), key],
    queryFn: async ({ signal }) => (await api.previewOD([key], signal)).find(item => item.flight_key === key) ?? null,
    retry: false,
    gcTime: 30_000,
  });
}

/** Read known runway values from existing detail/catalogue caches without issuing network requests. */
export function readCachedFlightRunways(
  queryClient: QueryClient,
  flightKeys: readonly string[],
): Map<string, string | null> {
  const result = new Map<string, string | null>();
  if (!flightKeys.length) return result;
  const wanted = new Set(flightKeys);
  for (const [, detail] of queryClient.getQueriesData<FlightDetail>({ queryKey: flightQueryKeys.details() })) {
    const key = detail?.summary.flight_key;
    if (key && wanted.has(key) && !result.has(key)) {
      result.set(key, detail.summary.runway ?? null);
    }
  }
  if (result.size === wanted.size) return result;
  for (const [, catalogue] of queryClient.getQueriesData<FlightCatalogue>({ queryKey: flightQueryKeys.catalogues() })) {
    if (!catalogue?.items) continue;
    for (const item of catalogue.items) {
      if (wanted.has(item.flight_key) && !result.has(item.flight_key)) {
        result.set(item.flight_key, item.runway ?? null);
      }
    }
    if (result.size === wanted.size) break;
  }
  return result;
}

/** Patch already-cached catalogue/detail runway values so inactive views stay fresh after manual rail edits. */
export function syncCachedFlightRunways(
  queryClient: QueryClient,
  flightKeys: readonly string[],
  runway: string | null,
) {
  if (!flightKeys.length) return;
  const target = new Set(flightKeys);
  queryClient.setQueriesData<FlightCatalogue>({ queryKey: flightQueryKeys.catalogues() }, existing => {
    if (!existing?.items?.some(item => target.has(item.flight_key))) return existing;
    return {
      ...existing,
      items: existing.items.map(item => (target.has(item.flight_key) ? { ...item, runway } : item)),
    };
  });
  queryClient.setQueriesData<FlightDetail>({ queryKey: flightQueryKeys.details() }, existing => {
    if (!existing || !target.has(existing.summary.flight_key)) return existing;
    return { ...existing, summary: { ...existing.summary, runway } };
  });
}

/** Synchronize cached geometries, details, and catalogues after flight field mutations. */
export async function invalidateAfterFlightFieldUpdate(queryClient: QueryClient, flightKeys: string[]) {
  if (!flightKeys.length) return;
  invalidateCachedFlightMatches(queryClient, flightKeys);
  const invalidations = [
    queryClient.invalidateQueries({ queryKey: flightQueryKeys.od() }),
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.libraries() }, { throwOnError: true }),
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.anomalies() }, { throwOnError: true }),
    queryClient.invalidateQueries({ queryKey: routeQueryKeys.geometries() }, { throwOnError: true }),
    queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() }, { throwOnError: true }),
  ];
  if (flightKeys.length === 1) {
    const [flightKey] = flightKeys;
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: [...flightQueryKeys.details(), flightKey] }, { throwOnError: true }),
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.geometry(flightKey) }, { throwOnError: true }),
    );
  } else {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.details() }, { throwOnError: true }),
      queryClient.invalidateQueries({ queryKey: flightQueryKeys.geometries() }, { throwOnError: true }),
    );
  }
  const results = await Promise.allSettled(invalidations);
  const failed = results.find(result => result.status === 'rejected');
  if (failed?.status === 'rejected') throw failed.reason;
}

/** Submit flight field updates in chunks respecting the backend batch size limit. */
async function updateFlightFieldInBatches(
  flightKeys: string[],
  value: string | null,
  chunkSize: number,
  submitBatch: (keys: string[], nextValue: string | null) => Promise<{ updated: number }>,
): Promise<FlightFieldBatchResult> {
  const completedKeys: string[] = [];
  let updated = 0;
  for (let offset = 0; offset < flightKeys.length; offset += chunkSize) {
    const chunk = flightKeys.slice(offset, offset + chunkSize);
    try {
      const result = await submitBatch(chunk, value);
      updated += result.updated;
      completedKeys.push(...chunk);
    } catch (failure) {
      return { updated, completedKeys, failedError: failure };
    }
  }
  return { updated, completedKeys, failedError: null };
}

/** Submit stand updates in chunks respecting the backend batch size limit. */
export function updateStandsInBatches(
  flightKeys: string[],
  standPosition: string | null,
  chunkSize = BATCH_STAND_UPDATE_LIMIT,
  submitBatch: (keys: string[], stand: string | null) => Promise<{ updated: number }> = api.updateStandsBatch,
): Promise<FlightFieldBatchResult> {
  return updateFlightFieldInBatches(flightKeys, standPosition, chunkSize, submitBatch);
}

/** Submit runway updates in chunks respecting the backend batch size limit. */
export function updateRunwaysInBatches(
  flightKeys: string[],
  runway: string | null,
  chunkSize = BATCH_STAND_UPDATE_LIMIT,
  submitBatch: (keys: string[], nextRunway: string | null) => Promise<{ updated: number }> = api.updateRunwaysBatch,
): Promise<FlightFieldBatchResult> {
  return updateFlightFieldInBatches(flightKeys, runway, chunkSize, submitBatch);
}


/** Observation edits also change the trajectory and any compact inspection-page snapshots. */
export async function invalidateAfterObservationUpdate(queryClient: QueryClient, key: string) {
  await queryClient.cancelQueries({ queryKey: flightQueryKeys.geometries() });
  await invalidateAfterFlightFieldUpdate(queryClient, [key]);
  await queryClient.fetchQuery(flightGeometryOptions(key));
  await queryClient.invalidateQueries({ queryKey: [...flightQueryKeys.geometries(), 'page'] });
}

export function standRecommendationOptions(key: string) {
  return queryOptions({
    queryKey: flightQueryKeys.standRecommendations(key),
    queryFn: ({ signal }) => api.recommendStands(key, signal),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
}
