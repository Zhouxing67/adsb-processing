import { flightGeometryOptions } from '@/api/flightQueries';
import { routeFlightsOptions } from '@/api/routeQueries';
import type { FlightGeometry, RouteComparisonTrajectory } from '@/api/types';
import type { UseQueryResult } from '@tanstack/react-query';
import { useQueries, useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { useRouteInspectionStore } from './useRouteInspectionStore';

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
  const flights = useQuery({ ...routeFlightsOptions(routeId ?? ''), enabled: routeId !== null });
  const items = flights.data?.items;
  const flightKeys = useMemo(() => {
    if (routeId === null) return EMPTY_KEYS;
    const keys = selectedKeys
      ?? (items ?? []).slice(0, ROUTE_COMPARISON_LIMIT).map(item => item.flight_key);
    return keys.length ? keys : EMPTY_KEYS;
  }, [routeId, selectedKeys, items]);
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
      const item = items?.find(item => item.flight_key === key);
      resolved.set(key, {
        flightKey: key, slot, geometry,
        label: String(item?.flight_number || item?.flight_id || geometry.flight_id),
      });
    });
    return resolved;
  }, [flightKeys, items, geometries.data]);
  const pendingFlightKeys = useMemo(() => {
    if (!flightKeys.length) return EMPTY_PENDING;
    return new Set(flightKeys.filter((_key, index) => geometries.fetching[index]));
  }, [flightKeys, geometries.fetching]);
  return {
    routeId, flightKeys, trajectories, pendingFlightKeys,
    loading: flights.isFetching || geometries.fetching.some(Boolean),
    error: flights.error ?? geometries.error,
  };
}
