import { flightCatalogueOptions, flightGeometryOptions } from '@/api/flightQueries';
import type { FlightGeometry, RouteComparisonTrajectory } from '@/api/types';
import type { UseQueryResult } from '@tanstack/react-query';
import { useQueries, useQuery } from '@tanstack/react-query';
import { formatFlightLabel } from '@/domain/features';
import { useMemo } from 'react';
import { comparisonKeys, useRouteInspectionStore } from './useRouteInspectionStore';

export const ROUTE_COMPARISON_LIMIT = 5;
const EMPTY_KEYS: string[] = [];
const EMPTY_TRAJECTORIES = new Map<string, RouteComparisonTrajectory>();
const EMPTY_PENDING = new Set<string>();

// combine structurally shares these arrays when only unrelated query metadata changes.
function combineGeometries(queries: UseQueryResult<FlightGeometry>[]) {
  return {
    data: queries.map(query => query.data),
    fetching: queries.map(query => query.isFetching),
    error: queries.find(query => query.error)?.error,
  };
}

/** Selection is client state; supporting flights and geometry stay in Query. */
export function useRouteComparison() {
  const routeId = useRouteInspectionStore(store => store.comparisonRouteId);
  const selectedKeys = useRouteInspectionStore(store => store.comparisonFlightKeys);
  const current = useRouteInspectionStore(store => store.selectedComparisonKey);
  return useFlightComparison(routeId, selectedKeys, current);
}

export function useFlightComparison(routeId: string | null, selectedKeys: string[] | null, current: string | null, stem = false) {
  const automatic = selectedKeys === null;
  const flights = useQuery({
    ...flightCatalogueOptions({
      ...(stem ? { stem_id: routeId ?? '', reference_only: true } : { route_id: routeId ?? '' }), page: 1, page_size: ROUTE_COMPARISON_LIMIT,
      sort_by: 'start_time', sort_dir: 'desc',
    }),
    enabled: routeId !== null && automatic,
  });
  const items = flights.data?.items;
  const fixed = useMemo(() => {
    if (routeId === null) return EMPTY_KEYS;
    const keys = selectedKeys
      ?? (items ?? []).slice(0, ROUTE_COMPARISON_LIMIT).map(item => item.flight_key);
    return keys.length ? keys : EMPTY_KEYS;
  }, [routeId, selectedKeys, items]);
  const flightKeys = useMemo(() => comparisonKeys(fixed, current), [fixed, current]);
  const geometries = useQueries({
    queries: flightKeys.map(flightGeometryOptions),
    combine: combineGeometries,
  });
  const trajectories = useMemo(() => {
    if (!flightKeys.length) return EMPTY_TRAJECTORIES;
    const resolved = new Map<string, RouteComparisonTrajectory>();
    flightKeys.forEach((key, slot) => {
      const geometry = geometries.data[slot];
      if (!geometry) return;
      resolved.set(key, {
        flightKey: key, slot, geometry,
        label: formatFlightLabel(geometry),
      });
    });
    return resolved;
  }, [flightKeys, geometries.data]);
  const pendingFlightKeys = useMemo(() => {
    if (!flightKeys.length) return EMPTY_PENDING;
    return new Set(flightKeys.filter((_key, index) => geometries.fetching[index]));
  }, [flightKeys, geometries.fetching]);
  return {
    routeId, fixed, flightKeys, trajectories, pendingFlightKeys,
    loading: (automatic && flights.isFetching) || geometries.fetching.some(Boolean),
    error: (automatic ? flights.error : null) ?? geometries.error,
  };
}
