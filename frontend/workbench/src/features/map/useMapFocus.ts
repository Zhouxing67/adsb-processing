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
    'focusRouteRequest' | 'focusFlightRequest' | 'focusFeatureRequest' | 'observationLocation'
  > {
  restored?: boolean;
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
  restored = false,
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
  observationLocation,
}: MapFocusOptions) {
  useTrafficFocus({ entries: routesRef.current, targetEntries: routeFocusEntries, request: focusRouteRequest, fitVersion: fitRoutesVersion,
    scope: routeFocusScope, enabled: routeFocusEnabled, getGeometry: routeGeometry, restored,
    zoomLocked: zoomLockedRef, getViewportSize, updateCamera, singleMaxZoom: 19, allMaxZoom: 18 });
  useTrafficFocus({ entries: flightsRef.current, targetEntries: flightFocusEntries, request: focusFlightRequest, fitVersion: fitMapVersion,
    scope: flightFocusScope, enabled: flightFocusEnabled, getGeometry: flightGeometry, restored,
    zoomLocked: zoomLockedRef, getViewportSize, updateCamera, singleMaxZoom: 20, allMaxZoom: 19 });

  const previousFeature = useRef(restored ? focusFeatureRequest : undefined);
  useEffect(() => {
    if (previousFeature.current === focusFeatureRequest) return;
    previousFeature.current = focusFeatureRequest;
    if (!focusFeatureRequest) return;
    const { feature } = focusFeatureRequest;
    if (feature.geometry.type === 'Point') {
      const [lng, lat] = feature.geometry.coordinates;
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
      updateCamera(current => ({
        ...current,
        longitude: (bounds.minLng + bounds.maxLng) / 2,
        latitude: (bounds.minLat + bounds.maxLat) / 2,
      }));
      return;
    }
    const { width, height } = getViewportSize();
    if (width <= 0 || height <= 0) return;
    const next = fitBoundsToCamera(bounds, width, height, {
      padding: 80,
      maxZoom: 17.5,
    });
    updateCamera(() => next);
  }, [focusFeatureRequest, zoomLockedRef, getViewportSize, updateCamera]);

  const previousLocation = useRef(restored ? observationLocation : undefined);
  useEffect(() => {
    if (previousLocation.current === observationLocation) return;
    previousLocation.current = observationLocation;
    if (!observationLocation) return;
    const [lat, lng] = observationLocation;
    updateCamera(current => ({
      ...current,
      longitude: lng,
      latitude: lat,
      zoom: zoomLockedRef.current ? current.zoom : clampDeckZoom(Math.max(current.zoom, 17)),
    }));
  }, [observationLocation, zoomLockedRef, updateCamera]);
}
