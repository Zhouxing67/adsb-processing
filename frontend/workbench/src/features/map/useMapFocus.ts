import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import type { Map as LeafletMap } from 'leaflet';
import L from 'leaflet';
import type { MutableRefObject, RefObject } from 'react';
import { useEffect } from 'react';
import { fitGeoJsonEntries } from './pathOverlay';
import type { MapViewProps } from './types';

interface MapFocusOptions extends Pick<MapViewProps, 'focusRouteRequest' | 'focusFlightRequest' | 'focusFeatureRequest' | 'observationLocation'> {
  mapRef: RefObject<LeafletMap>;
  routesRef: MutableRefObject<Map<string, MapRouteEntry>>;
  flightsRef: MutableRefObject<Map<string, MapFlightEntry>>;
  zoomLockedRef: RefObject<boolean>;
  fitRoutesVersion: number;
  fitMapVersion: number;
}

export function useMapFocus({
  mapRef,
  routesRef,
  flightsRef,
  zoomLockedRef,
  focusRouteRequest,
  fitRoutesVersion,
  focusFlightRequest,
  fitMapVersion,
  focusFeatureRequest,
  observationLocation,
}: MapFocusOptions) {
  useEffect(() => {
    const map = mapRef.current;
    if (!map || (!focusRouteRequest && fitRoutesVersion === 0)) return;
    fitGeoJsonEntries(map, routesRef.current, focusRouteRequest?.key, entry => entry.geometry.path, {
      single: 20,
      all: 19,
    });
  }, [mapRef, routesRef, focusRouteRequest, fitRoutesVersion]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || (!focusFlightRequest && fitMapVersion === 0)) return;
    fitGeoJsonEntries(map, flightsRef.current, focusFlightRequest?.key, entry => entry.geometry.flight, {
      single: 21,
      all: 20,
    });
  }, [mapRef, flightsRef, focusFlightRequest, fitMapVersion]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focusFeatureRequest) return;
    map.invalidateSize({ animate: false, pan: false });
    const { feature } = focusFeatureRequest;
    if (feature.geometry.type === 'Point') {
      const [lng, lat] = feature.geometry.coordinates;
      if (zoomLockedRef.current) {
        map.panTo([lat, lng], { animate: false });
      } else {
        map.setView([lat, lng], Math.max(map.getZoom(), 18), { animate: false });
      }
    } else {
      const bounds = L.geoJSON(feature as never).getBounds();
      if (bounds.isValid()) {
        if (zoomLockedRef.current) {
          map.panTo(bounds.getCenter(), { animate: false });
        } else {
          map.fitBounds(bounds, { padding: [80, 80], maxZoom: 18.5, animate: false });
        }
      }
    }
  }, [mapRef, focusFeatureRequest, zoomLockedRef]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !observationLocation) return;
    map.invalidateSize({ animate: false, pan: false });
    map.setView(observationLocation, Math.max(map.getZoom(), 18), { animate: false });
  }, [mapRef, observationLocation]);
}
