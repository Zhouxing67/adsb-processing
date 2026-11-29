import { useMemo } from 'react';
import { create } from 'zustand';
import { useShallow } from 'zustand/react/shallow';
import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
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
} from './mapLayerCollection';
import type { MapLayerCollection, MapLayerInput } from './mapLayerCollection';

export type MapFlightInput = MapLayerInput<MapFlightEntry>;
export type MapRouteInput = MapLayerInput<MapRouteEntry>;

export type MapLayerAction =
  | { type: 'map-flight'; key: string; value: MapFlightInput | null }
  | { type: 'map-flights-batch'; entries: Array<{ key: string; value: MapFlightInput }> }
  | { type: 'replace-map-flights-batch'; entries: Array<{ key: string; value: MapFlightInput }>; isolateFirst?: boolean; preserveView?: boolean }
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

const mapLayerActionTypes = new Set<MapLayerAction['type']>([
  'map-flight', 'map-flights-batch', 'replace-map-flights-batch', 'clear-map-flights',
  'isolate-flight', 'highlight-flight', 'focus-flight', 'fit-map-flights', 'toggle-map-flights-group',
  'map-route', 'map-routes-batch', 'replace-map-routes-batch', 'remove-map-routes-batch',
  'clear-map-routes', 'isolate-route', 'highlight-route', 'focus-route', 'fit-map-routes',
  'toggle-map-routes-group',
]);

export function isMapLayerAction(action: { type: string }): action is MapLayerAction {
  return mapLayerActionTypes.has(action.type as MapLayerAction['type']);
}

interface MapLayerState {
  flightsLayer: MapLayerCollection<MapFlightEntry>;
  routesLayer: MapLayerCollection<MapRouteEntry>;
  dispatchMapLayer(action: MapLayerAction): void;
}

export const useMapLayerStore = create<MapLayerState>(set => ({
  flightsLayer: createMapLayerCollection<MapFlightEntry>(),
  routesLayer: createMapLayerCollection<MapRouteEntry>(),
  dispatchMapLayer: action => set(state => {
    switch (action.type) {
      case 'map-flight':
        return { flightsLayer: upsertLayerEntry(state.flightsLayer, action.key, action.value) };
      case 'map-flights-batch':
        return { flightsLayer: addLayerBatch(state.flightsLayer, action.entries) };
      case 'replace-map-flights-batch':
        return { flightsLayer: replaceLayerBatch(state.flightsLayer, action.entries, { isolateFirst: action.isolateFirst }) };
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

export function useWorkspaceMapLayers() {
  const {
    flightEntries, flightVisible, isolatedFlightKey, flightFocusRequest, flightFitVersion,
    routeEntries, routeVisible, isolatedRouteId, routeFocusRequest, routeFitVersion,
  } = useMapLayerStore(useShallow(store => ({
    flightEntries: store.flightsLayer.entries,
    flightVisible: store.flightsLayer.visible,
    isolatedFlightKey: store.flightsLayer.isolatedKey,
    flightFocusRequest: store.flightsLayer.focusRequest,
    flightFitVersion: store.flightsLayer.fitVersion,
    routeEntries: store.routesLayer.entries,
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
    hasMapFlights: flightEntries.size > 0,
    hasMapRoutes: routeEntries.size > 0,
    visibleMapFlights,
    visibleMapRoutes,
    flightFocusRequest,
    flightFitVersion,
    routeFocusRequest,
    routeFitVersion,
  };
}
