import { flightQueryKeys } from '@/api/flightQueries';
import { routeQueryKeys, routeGeometryOptions } from '@/api/routeQueries';
import type { FlightGeometry, MapFlightEntry, MapRouteEntry, RouteGeometry } from '@/api/types';
import type { MapLayerCollection, MapLayerInput } from '@/state/map/mapLayerCollection';
import {
  addLayerBatch,
  clearLayerCollection,
  createMapLayerCollection,
  fitLayerCollection,
  focusLayerEntry,
  highlightLayerEntry,
  isolateLayerEntry,
  removeLayerBatch,
  replaceLayerBatch,
  toggleLayerVisible,
  upsertLayerEntry,
} from '@/state/map/mapLayerCollection';
import type { QueryClient } from '@tanstack/react-query';
import { useQueries, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { create } from 'zustand';
import { useShallow } from 'zustand/react/shallow';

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

interface MapLayerState {
  flightsLayer: MapLayerCollection<MapFlightMeta>;
  routesLayer: MapLayerCollection<MapRouteMeta>;
  hoveredTarget: MapHoverTarget | null;
  setHoveredTarget(target: MapHoverTarget | null): void;
  dispatchMapLayer(action: MapLayerAction): void;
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
        return { flightsLayer: replaceLayerBatch(state.flightsLayer, action.entries, { isolateFirst: action.isolateFirst }) };
      case 'remove-map-flights-batch':
        return { flightsLayer: removeLayerBatch(state.flightsLayer, action.flightKeys) };
      case 'clear-map-flights':
        return { flightsLayer: clearLayerCollection(state.flightsLayer) };
      case 'isolate-flight':
        return { flightsLayer: isolateLayerEntry(state.flightsLayer, action.key) };
      case 'highlight-flight':
        return { flightsLayer: highlightLayerEntry(state.flightsLayer, action.key) };
      case 'focus-flight':
        return { flightsLayer: focusLayerEntry(state.flightsLayer, action.key) };
      case 'fit-map-flights':
        return { flightsLayer: fitLayerCollection(state.flightsLayer) };
      case 'toggle-map-flights-group':
        return { flightsLayer: toggleLayerVisible(state.flightsLayer) };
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
            { isolateFirst: action.isolateFirst },
          ),
        };
      case 'remove-map-routes-batch':
        return { routesLayer: removeLayerBatch(state.routesLayer, action.routeIds) };
      case 'clear-map-routes':
        return { routesLayer: clearLayerCollection(state.routesLayer) };
      case 'isolate-route':
        return { routesLayer: isolateLayerEntry(state.routesLayer, action.routeId) };
      case 'highlight-route':
        return { routesLayer: highlightLayerEntry(state.routesLayer, action.routeId) };
      case 'focus-route':
        return { routesLayer: focusLayerEntry(state.routesLayer, action.routeId) };
      case 'fit-map-routes':
        return { routesLayer: fitLayerCollection(state.routesLayer) };
      case 'toggle-map-routes-group':
        return { routesLayer: toggleLayerVisible(state.routesLayer) };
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

export function useResolvedMapFlights(projection?: Map<string, MapFlightMeta>): Map<string, MapFlightEntry> {
  const queryClient = useQueryClient();
  const entries = useMapLayerStore(store => store.flightsLayer.entries);
  const version = useGeometryCacheVersion('flights');
  return useMemo(() => {
    void version;
    return resolveMapFlights(queryClient, projection ?? entries);
  }, [queryClient, entries, projection, version]);
}

export function useResolvedMapRoutes(projection?: Map<string, MapRouteMeta>): Map<string, MapRouteEntry> {
  const queryClient = useQueryClient();
  const entries = useMapLayerStore(store => store.routesLayer.entries);
  useQueries({ queries: projection ? [] : [...entries.keys()].map(routeGeometryOptions) });
  const version = useGeometryCacheVersion('routes');
  return useMemo(() => {
    void version;
    return resolveMapRoutes(queryClient, projection ?? entries);
  }, [queryClient, entries, projection, version]);
}

export function useWorkspaceMapLayers() {
  const flightEntries = useResolvedMapFlights();
  const routeEntries = useResolvedMapRoutes();
  const {
    flightVisible, isolatedFlightKey, flightFocusRequest, flightFitVersion,
    routeVisible, isolatedRouteId, routeFocusRequest, routeFitVersion,
  } = useMapLayerStore(useShallow(store => ({
    flightVisible: store.flightsLayer.visible,
    isolatedFlightKey: store.flightsLayer.isolatedKey,
    flightFocusRequest: store.flightsLayer.focusRequest,
    flightFitVersion: store.flightsLayer.fitVersion,
    routeVisible: store.routesLayer.visible,
    isolatedRouteId: store.routesLayer.isolatedKey,
    routeFocusRequest: store.routesLayer.focusRequest,
    routeFitVersion: store.routesLayer.fitVersion,
  })));

  const visibleMapFlights = useMemo(() => {
    if (!flightVisible) return EMPTY_FLIGHTS;
    if (isolatedFlightKey && flightEntries.has(isolatedFlightKey)) {
      return new Map([[isolatedFlightKey, flightEntries.get(isolatedFlightKey)!]]);
    }
    return flightEntries;
  }, [flightVisible, isolatedFlightKey, flightEntries]);

  const visibleMapRoutes = useMemo(() => {
    if (!routeVisible) return EMPTY_ROUTES;
    if (isolatedRouteId && routeEntries.has(isolatedRouteId)) {
      return new Map([[isolatedRouteId, routeEntries.get(isolatedRouteId)!]]);
    }
    return routeEntries;
  }, [routeVisible, isolatedRouteId, routeEntries]);

  return {
    flightEntries, routeEntries, flightVisible, routeVisible,
    visibleMapFlights,
    visibleMapRoutes,
    flightFocusRequest,
    flightFitVersion,
    routeFocusRequest,
    routeFitVersion,
  };
}
