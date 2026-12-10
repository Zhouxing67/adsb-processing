import { flightQueryKeys } from '@/api/flightQueries';
import { routeQueryKeys } from '@/api/routeQueries';
import type { FlightGeometry, MapFlightEntry, MapRouteEntry, RouteGeometry } from '@/api/types';
import type { MapLayerCollection, MapLayerInput } from '@/state/map/mapLayerCollection';
import {
  addLayerBatch,
  clearLayerCollection,
  createMapLayerCollection,
  highlightLayerEntry,
  removeLayerBatch,
  replaceLayerBatch,
  upsertLayerEntry,
} from '@/state/map/mapLayerCollection';
import type { QueryClient } from '@tanstack/react-query';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { create } from 'zustand';

export interface MapFlightMeta {
  label: string;
  slot: number;
  trajectoryVisible: boolean;
  pathVisible: boolean;
}

export interface MapRouteMeta {
  label: string;
  slot: number;
  visible: boolean;
}

export type MapFlightInput = MapLayerInput<MapFlightMeta>;
export type MapRouteInput = MapLayerInput<MapRouteMeta>;

export type MapLayerAction =
  | { type: 'map-flight'; key: string; value: MapFlightInput | null }
  | { type: 'map-flights-batch'; entries: Array<{ key: string; value: MapFlightInput }> }
  | { type: 'replace-map-flights-batch'; entries: Array<{ key: string; value: MapFlightInput }>; isolateFirst?: boolean; preserveView?: boolean }
  | { type: 'remove-map-flights-batch'; flightKeys: string[] }
  | { type: 'clear-map-flights' }
  | { type: 'isolate-flight'; key: string | null }
  | { type: 'highlight-flight'; key: string | null }
  | { type: 'focus-flight'; key: string; preserveView?: boolean }
  | { type: 'fit-map-flights'; preserveView?: boolean }
  | { type: 'toggle-map-flights-group' }
  | { type: 'map-route'; routeId: string; value: MapRouteInput | null }
  | { type: 'map-routes-batch'; entries: Array<{ routeId: string; value: MapRouteInput }> }
  | { type: 'replace-map-routes-batch'; entries: Array<{ routeId: string; value: MapRouteInput }>; isolateFirst?: boolean; preserveView?: boolean }
  | { type: 'remove-map-routes-batch'; routeIds: string[] }
  | { type: 'clear-map-routes' }
  | { type: 'isolate-route'; routeId: string | null }
  | { type: 'highlight-route'; routeId: string | null }
  | { type: 'focus-route'; routeId: string; preserveView?: boolean }
  | { type: 'fit-map-routes'; preserveView?: boolean }
  | { type: 'toggle-map-routes-group' };

export interface MapHoverTarget {
  kind: 'flight' | 'route';
  key: string;
}

type MapCollectionAction = Exclude<MapLayerAction, { type:
  | 'isolate-flight' | 'focus-flight' | 'fit-map-flights' | 'toggle-map-flights-group'
  | 'isolate-route' | 'focus-route' | 'fit-map-routes' | 'toggle-map-routes-group'
}>;

interface MapLayerState {
  flightsLayer: MapLayerCollection<MapFlightMeta>;
  routesLayer: MapLayerCollection<MapRouteMeta>;
  hoveredTarget: MapHoverTarget | null;
  setHoveredTarget(target: MapHoverTarget | null): void;
  dispatchMapLayer(action: MapCollectionAction): void;
}

export const useMapLayerStore = create<MapLayerState>(set => ({
  flightsLayer: createMapLayerCollection<MapFlightMeta>(),
  routesLayer: createMapLayerCollection<MapRouteMeta>(),
  hoveredTarget: null,
  setHoveredTarget: target =>
    set(state =>
      state.hoveredTarget?.kind === target?.kind && state.hoveredTarget?.key === target?.key
        ? state
        : { hoveredTarget: target },
    ),
  dispatchMapLayer: action => set(state => {
    switch (action.type) {
      case 'map-flight':
        return { flightsLayer: upsertLayerEntry(state.flightsLayer, action.key, action.value) };
      case 'map-flights-batch':
        return { flightsLayer: addLayerBatch(state.flightsLayer, action.entries) };
      case 'replace-map-flights-batch':
        return { flightsLayer: replaceLayerBatch(state.flightsLayer, action.entries) };
      case 'remove-map-flights-batch':
        return { flightsLayer: removeLayerBatch(state.flightsLayer, action.flightKeys) };
      case 'clear-map-flights':
        return { flightsLayer: clearLayerCollection(state.flightsLayer) };
      case 'highlight-flight':
        return { flightsLayer: highlightLayerEntry(state.flightsLayer, action.key) };
      case 'map-route':
        return { routesLayer: upsertLayerEntry(state.routesLayer, action.routeId, action.value) };
      case 'map-routes-batch':
        if (!action.entries.length) return state;
        return {
          routesLayer: addLayerBatch(
            state.routesLayer,
            action.entries.map(({ routeId, value }) => ({ key: routeId, value })),
          ),
        };
      case 'replace-map-routes-batch':
        return {
          routesLayer: replaceLayerBatch(
            state.routesLayer,
            action.entries.map(({ routeId, value }) => ({ key: routeId, value })),
          ),
        };
      case 'remove-map-routes-batch':
        return { routesLayer: removeLayerBatch(state.routesLayer, action.routeIds) };
      case 'clear-map-routes':
        return { routesLayer: clearLayerCollection(state.routesLayer) };
      case 'highlight-route':
        return { routesLayer: highlightLayerEntry(state.routesLayer, action.routeId) };
    }
  }),
}));

const EMPTY_FLIGHTS: Map<string, MapFlightEntry> = new Map();
const EMPTY_ROUTES: Map<string, MapRouteEntry> = new Map();

function useGeometryCacheVersion(domain: 'flights' | 'routes'): number {
  const queryClient = useQueryClient();
  const [version, setVersion] = useState(0);
  useEffect(() => {
    return queryClient.getQueryCache().subscribe(event => {
      if (event.type !== 'updated' && event.type !== 'added' && event.type !== 'removed') return;
      const key = event.query.queryKey;
      if (key[0] === domain && key[1] === 'geometry') {
        setVersion(v => v + 1);
      }
    });
  }, [queryClient, domain]);
  return version;
}

export function resolveMapFlights(
  queryClient: QueryClient,
  entries: Map<string, MapFlightMeta>,
): Map<string, MapFlightEntry> {
  if (entries.size === 0) return EMPTY_FLIGHTS;
  const resolved = new Map<string, MapFlightEntry>();
  for (const [key, meta] of entries) {
    const geometry = queryClient.getQueryData<FlightGeometry>(flightQueryKeys.geometry(key));
    if (geometry) {
      resolved.set(key, { ...meta, geometry });
    }
  }
  return resolved;
}

function resolveMapRoutes(
  queryClient: QueryClient,
  entries: Map<string, MapRouteMeta>,
): Map<string, MapRouteEntry> {
  if (entries.size === 0) return EMPTY_ROUTES;
  const resolved = new Map<string, MapRouteEntry>();
  for (const [routeId, meta] of entries) {
    const geometry = queryClient.getQueryData<RouteGeometry>(routeQueryKeys.geometry(routeId));
    if (geometry) {
      resolved.set(routeId, { ...meta, geometry });
    }
  }
  return resolved;
}

export function useResolvedMapFlights(projection: Map<string, MapFlightMeta>): Map<string, MapFlightEntry> {
  const queryClient = useQueryClient();
  const version = useGeometryCacheVersion('flights');
  return useMemo(() => {
    void version;
    return resolveMapFlights(queryClient, projection);
  }, [queryClient, projection, version]);
}

export function useResolvedMapRoutes(projection: Map<string, MapRouteMeta>): Map<string, MapRouteEntry> {
  const queryClient = useQueryClient();
  const version = useGeometryCacheVersion('routes');
  return useMemo(() => {
    void version;
    return resolveMapRoutes(queryClient, projection);
  }, [queryClient, projection, version]);
}
