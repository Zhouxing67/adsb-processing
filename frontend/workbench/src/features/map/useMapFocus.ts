import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import type { MutableRefObject } from 'react';
import { useEffect } from 'react';
import {
  clampDeckZoom,
  createEmptyBounds,
  extendBoundsWithGeometry,
  fitBoundsToCamera,
  isValidBounds,
  type MapCameraState,
} from './deckViewport';
import { computeGeoJsonEntriesBounds } from './pathOverlay';
import type { MapViewProps } from './types';

interface MapFocusOptions
  extends Pick<
    MapViewProps,
    'focusRouteRequest' | 'focusFlightRequest' | 'focusFeatureRequest' | 'observationLocation'
  > {
  routesRef: MutableRefObject<Map<string, MapRouteEntry>>;
  flightsRef: MutableRefObject<Map<string, MapFlightEntry>>;
  zoomLockedRef: MutableRefObject<boolean>;
  getViewportSize(): { width: number; height: number };
  updateCamera(updater: (current: MapCameraState) => MapCameraState): void;
  fitRoutesVersion: number;
  fitMapVersion: number;
}

export function useMapFocus({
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
  useEffect(() => {
    if (!focusRouteRequest && fitRoutesVersion === 0) return;
    const bounds = computeGeoJsonEntriesBounds(
      routesRef.current,
      focusRouteRequest?.key,
      entry => entry.geometry.path,
    );
    if (!bounds) return;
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
      padding: 55,
      maxZoom: focusRouteRequest?.key ? 19 : 18,
    });
    updateCamera(() => next);
  }, [routesRef, zoomLockedRef, getViewportSize, updateCamera, focusRouteRequest, fitRoutesVersion]);

  useEffect(() => {
    if (!focusFlightRequest && fitMapVersion === 0) return;
    const bounds = computeGeoJsonEntriesBounds(
      flightsRef.current,
      focusFlightRequest?.key,
      entry => entry.geometry.flight,
    );
    if (!bounds) return;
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
      padding: 55,
      maxZoom: focusFlightRequest?.key ? 20 : 19,
    });
    updateCamera(() => next);
  }, [flightsRef, zoomLockedRef, getViewportSize, updateCamera, focusFlightRequest, fitMapVersion]);

  useEffect(() => {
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

  useEffect(() => {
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
