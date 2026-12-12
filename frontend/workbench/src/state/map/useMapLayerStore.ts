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
import { useQueries } from '@tanstack/react-query';
import { useMemo } from 'react';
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


// Observe both the parked manual layer and the inspection page. Single and
// compact batch queries own fetching, so observing a page never fans out.
function useGeometryEntries<M, G>(
  projection: Map<string, M>,
  manual: Map<string, M>,
  queryKey: (key: string) => readonly string[],
) {
  const keys = useMemo(() => [...new Set([...projection.keys(), ...manual.keys()])], [projection, manual]);
  const data = useQueries({
    queries: keys.map(key => ({ queryKey: queryKey(key), enabled: false })),
    combine: geometryData,
  });
  return useMemo(() => {
    const entries = new Map<string, M & { geometry: G }>();
    keys.forEach((key, index) => {
      const meta = projection.get(key);
      const geometry = data[index] as G | undefined;
      if (meta && geometry) entries.set(key, { ...meta, geometry });
    });
    return entries;
  }, [keys, data, projection]);
}

function geometryData(results: { data: unknown }[]) {
  return results.map(result => result.data);
}

export function useResolvedMapFlights(projection: Map<string, MapFlightMeta>): Map<string, MapFlightEntry> {
  const manual = useMapLayerStore(state => state.flightsLayer.entries);
  return useGeometryEntries<MapFlightMeta, FlightGeometry>(projection, manual, flightQueryKeys.geometry);
}

export function useResolvedMapRoutes(projection: Map<string, MapRouteMeta>): Map<string, MapRouteEntry> {
  const manual = useMapLayerStore(state => state.routesLayer.entries);
  return useGeometryEntries<MapRouteMeta, RouteGeometry>(projection, manual, routeQueryKeys.geometry);
}
