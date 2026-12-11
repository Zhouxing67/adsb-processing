import { createMapFocusHistory } from '@/state/map/useMapCameraStore';
import type { MapFocusHistory } from '@/state/map/useMapCameraStore';
import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import type { MutableRefObject } from 'react';
import { useEffect, useRef } from 'react';
import {
  clampDeckZoom,
  createEmptyBounds,
  extendBoundsWithGeometry,
  fitBoundsToCamera,
  isValidBounds,
  type MapCameraState,
} from './deckViewport';
import { useTrafficFocus } from './useTrafficFocus';
import type { MapViewProps } from './types';

interface MapFocusOptions
  extends Pick<
    MapViewProps,
    'focusRouteRequest' | 'focusFlightRequest' | 'focusFeatureRequest'
  > {
  history?: MapFocusHistory;
  viewportSize?: { width: number; height: number };
  flightFocusEntries?: Map<string, MapFlightEntry>;
  routeFocusEntries?: Map<string, MapRouteEntry>;
  routeFocusScope?: string; flightFocusScope?: string;
  routeFocusEnabled?: boolean; flightFocusEnabled?: boolean;
  routesRef: MutableRefObject<Map<string, MapRouteEntry>>;
  flightsRef: MutableRefObject<Map<string, MapFlightEntry>>;
  zoomLockedRef: MutableRefObject<boolean>;
  getViewportSize(): { width: number; height: number };
  updateCamera(updater: (current: MapCameraState) => MapCameraState): void;
  fitRoutesVersion: number;
  fitMapVersion: number;
}

const routeGeometry = (entry: MapRouteEntry) => entry.geometry.path;
const flightGeometry = (entry: MapFlightEntry) => entry.geometry.flight;

export function useMapFocus({
  history, viewportSize,
  flightFocusEntries, routeFocusEntries,
  routeFocusScope = 'manual', flightFocusScope = 'manual',
  routeFocusEnabled = true, flightFocusEnabled = true,
  routesRef,
  flightsRef,
  zoomLockedRef,
  getViewportSize,
  updateCamera,
  focusRouteRequest,
  fitRoutesVersion,
  focusFlightRequest,
  fitMapVersion,
  focusFeatureRequest,
}: MapFocusOptions) {
  const localHistory = useRef<MapFocusHistory | null>(null);
  if (!localHistory.current) localHistory.current = createMapFocusHistory();
  const focusHistory = history ?? localHistory.current;
  useTrafficFocus({ entries: routesRef.current, targetEntries: routeFocusEntries, request: focusRouteRequest, fitVersion: fitRoutesVersion,
    scope: routeFocusScope, enabled: routeFocusEnabled, getGeometry: routeGeometry, memory: focusHistory.routes, viewportSize,
    zoomLocked: zoomLockedRef, getViewportSize, updateCamera, singleMaxZoom: 19, allMaxZoom: 18 });
  useTrafficFocus({ entries: flightsRef.current, targetEntries: flightFocusEntries, request: focusFlightRequest, fitVersion: fitMapVersion,
    scope: flightFocusScope, enabled: flightFocusEnabled, getGeometry: flightGeometry, memory: focusHistory.flights, viewportSize,
    zoomLocked: zoomLockedRef, getViewportSize, updateCamera, singleMaxZoom: 20, allMaxZoom: 19 });

  useEffect(() => {
    if (focusHistory.feature === focusFeatureRequest) return;
    if (!focusFeatureRequest) return;
    const { width, height } = getViewportSize();
    if (width <= 0 || height <= 0) return;
    const { feature } = focusFeatureRequest;
    if (feature.geometry.type === 'Point') {
      const [lng, lat] = feature.geometry.coordinates;
      focusHistory.feature = focusFeatureRequest;
      updateCamera(current => ({
        ...current,
        longitude: lng,
        latitude: lat,
        zoom: zoomLockedRef.current ? current.zoom : clampDeckZoom(Math.max(current.zoom, 17)),
      }));
      return;
    }
    const bounds = createEmptyBounds();
    extendBoundsWithGeometry(bounds, feature.geometry);
    if (!isValidBounds(bounds)) return;
    if (zoomLockedRef.current) {
      focusHistory.feature = focusFeatureRequest;
      updateCamera(current => ({
        ...current,
        longitude: (bounds.minLng + bounds.maxLng) / 2,
        latitude: (bounds.minLat + bounds.maxLat) / 2,
      }));
      return;
    }
    const next = fitBoundsToCamera(bounds, width, height, {
      padding: 80,
      maxZoom: 17.5,
    });
    focusHistory.feature = focusFeatureRequest;
    updateCamera(() => next);
  }, [focusFeatureRequest, focusHistory, viewportSize, zoomLockedRef, getViewportSize, updateCamera]);

}
