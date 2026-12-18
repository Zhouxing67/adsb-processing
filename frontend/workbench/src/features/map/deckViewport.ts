import { WebMercatorViewport } from '@deck.gl/core';
import type { SelectedFeature, SourceEdgeFeature } from '@/api/types';

export const DECK_MIN_ZOOM = 2;
export const DECK_MAX_ZOOM = 25;

import type { MapCameraState } from '@/domain/mapCamera';
export type { MapCameraState } from '@/domain/mapCamera';

export interface GeoBounds2D {
  minLng: number;
  minLat: number;
  maxLng: number;
  maxLat: number;
}

export interface ObservationPick {
  kind: 'observation';
  hoverId: string;
  observationId: string;
  position: [number, number];
  tooltip: string;
}

export interface NumberedObservationPick extends ObservationPick { sequence: number; deleted?: boolean }

export type DeckPickItem =
  | ObservationPick
  | { kind: 'graph-feature'; feature: SelectedFeature; tooltip: string; hoverId: string }
  | { kind: 'source-edge'; feature: SourceEdgeFeature; tooltip: string; hoverId: string }
  | { kind: 'flight'; key: string; tooltip: string; hoverId: string; comparison?: boolean }
  | { kind: 'route'; key: string; tooltip: string; hoverId: string };

export const DEFAULT_CAMERA: MapCameraState = {
  longitude: 116.58,
  latitude: 40.08,
  zoom: 14,
  pitch: 0,
  bearing: 0,
  minZoom: DECK_MIN_ZOOM,
  maxZoom: DECK_MAX_ZOOM,
};

export function createViewport(camera: MapCameraState, width: number, height: number): WebMercatorViewport {
  return new WebMercatorViewport({
    width: Math.max(1, width),
    height: Math.max(1, height),
    longitude: camera.longitude,
    latitude: camera.latitude,
    zoom: camera.zoom,
    pitch: camera.pitch,
    bearing: camera.bearing,
  });
}

export function clampDeckZoom(zoom: number, maxZoom = DECK_MAX_ZOOM): number {
  return Math.min(Math.min(maxZoom, DECK_MAX_ZOOM), Math.max(DECK_MIN_ZOOM, zoom));
}

export function extendBoundsWithCoord(bounds: GeoBounds2D, lng: number, lat: number): void {
  if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;
  if (lng < bounds.minLng) bounds.minLng = lng;
  if (lng > bounds.maxLng) bounds.maxLng = lng;
  if (lat < bounds.minLat) bounds.minLat = lat;
  if (lat > bounds.maxLat) bounds.maxLat = lat;
}

export function createEmptyBounds(): GeoBounds2D {
  return {
    minLng: Infinity,
    minLat: Infinity,
    maxLng: -Infinity,
    maxLat: -Infinity,
  };
}

export function isValidBounds(bounds: GeoBounds2D | null | undefined): bounds is GeoBounds2D {
  return Boolean(
    bounds &&
      Number.isFinite(bounds.minLng) &&
      Number.isFinite(bounds.maxLng) &&
      Number.isFinite(bounds.minLat) &&
      Number.isFinite(bounds.maxLat) &&
      bounds.minLng <= bounds.maxLng &&
      bounds.minLat <= bounds.maxLat,
  );
}

export function extendBoundsWithGeometry(
  bounds: GeoBounds2D,
  geometry: { type: string; coordinates: unknown } | null | undefined,
): void {
  if (!geometry) return;
  if (geometry.type === 'Point') {
    const [lng, lat] = geometry.coordinates as [number, number];
    extendBoundsWithCoord(bounds, lng, lat);
  } else if (geometry.type === 'LineString') {
    const coords = geometry.coordinates as Array<[number, number]>;
    for (let i = 0; i < coords.length; i += 1) {
      extendBoundsWithCoord(bounds, coords[i][0], coords[i][1]);
    }
  } else if (geometry.type === 'MultiLineString') {
    const lines = geometry.coordinates as Array<Array<[number, number]>>;
    for (let i = 0; i < lines.length; i += 1) {
      for (let j = 0; j < lines[i].length; j += 1) {
        extendBoundsWithCoord(bounds, lines[i][j][0], lines[i][j][1]);
      }
    }
  }
}

export function fitBoundsToCamera(
  bounds: GeoBounds2D,
  width: number,
  height: number,
  options?: { padding?: number; maxZoom?: number },
): MapCameraState {
  const safeWidth = Math.max(1, width);
  const safeHeight = Math.max(1, height);
  const maxZoom = options?.maxZoom ?? DECK_MAX_ZOOM;
  const rawPadding = options?.padding ?? 24;
  const maxPadding = Math.max(0, Math.floor(Math.min(safeWidth, safeHeight) / 2) - 4);
  const padding = Math.min(rawPadding, maxPadding);

  const lngSpan = Math.abs(bounds.maxLng - bounds.minLng);
  const latSpan = Math.abs(bounds.maxLat - bounds.minLat);
  if (lngSpan < 1e-9 && latSpan < 1e-9) {
    return {
      ...DEFAULT_CAMERA,
      longitude: bounds.minLng,
      latitude: bounds.minLat,
      zoom: clampDeckZoom(Math.min(maxZoom, 17)),
    };
  }

  const viewport = new WebMercatorViewport({
    width: safeWidth,
    height: safeHeight,
    longitude: (bounds.minLng + bounds.maxLng) / 2,
    latitude: (bounds.minLat + bounds.maxLat) / 2,
    zoom: 12,
  });
  const fitted = viewport.fitBounds(
    [
      [bounds.minLng, bounds.minLat],
      [bounds.maxLng, bounds.maxLat],
    ],
    { padding },
  );
  return {
    ...DEFAULT_CAMERA,
    longitude: fitted.longitude,
    latitude: fitted.latitude,
    zoom: clampDeckZoom(fitted.zoom, maxZoom),
  };
}

export function pointToSegmentDistancePx(
  p: [number, number],
  a: [number, number],
  b: [number, number],
): number {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const lenSq = dx * dx + dy * dy;
  if (lenSq <= 1e-12) {
    return Math.hypot(p[0] - a[0], p[1] - a[1]);
  }
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / lenSq));
  const projX = a[0] + t * dx;
  const projY = a[1] + t * dy;
  return Math.hypot(p[0] - projX, p[1] - projY);
}
