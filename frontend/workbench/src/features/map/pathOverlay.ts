import L from 'leaflet';
import type { LngLat } from '@/domain/geometry';
import {
  canonicalSegmentKey,
  computeOffsetMiterJoin,
  offsetPolylineSegment,
  segmentScreenAngleDegrees,
} from '@/domain/geometry';

export interface PathFeatureLike {
  geometry: {
    type: string;
    coordinates: unknown;
  };
}

export interface PathCollectionLike<F extends PathFeatureLike = PathFeatureLike> {
  features: F[];
}

const EARTH_EQUATOR_METERS_PER_PX = 156_543.03392;
const BASE_LANE_SPACING_PX = 6.5;
const MAX_BUNDLE_WIDTH_PX = 36;
const FALLBACK_ZOOM = 17.5;

function traversalToken(id: string, featureIndex: number): string {
  return `${id}#${featureIndex}`;
}

function sameEndpoint(a: LngLat, b: LngLat): boolean {
  return Math.abs(a[0] - b[0]) < 1e-6 && Math.abs(a[1] - b[1]) < 1e-6;
}

/** Converts a screen-pixel distance at `(lat, zoom)` into approximate ground meters. */
export function metersPerPixelAtZoom(latitude: number, zoom: number): number {
  const cosLat = Math.max(0.1, Math.cos(latitude * (Math.PI / 180)));
  return (EARTH_EQUATOR_METERS_PER_PX * cosLat) / Math.pow(2, zoom);
}

/**
 * Computes per-lane spacing in meters so that parallel bundles stay readable across zoom levels
 * and never exceed `MAX_BUNDLE_WIDTH_PX` on screen.
 */
export function computeAdaptiveLaneSpacingMeters(
  occupantCount: number,
  latitude: number,
  zoom = FALLBACK_ZOOM,
): number {
  if (occupantCount <= 1) return 0;
  const lanePx = Math.min(BASE_LANE_SPACING_PX, MAX_BUNDLE_WIDTH_PX / (occupantCount - 1));
  return lanePx * metersPerPixelAtZoom(latitude, zoom);
}

/**
 * Collects per-traversal-step occupants for each undirected edge.
 * Using `id#featureIndex` tokens allows both multi-route sharing AND single-route reversals
 * (backtracking along the same edge) to fan out cleanly into separate lanes.
 */
export function buildEdgeOccupants(
  items: Array<{ id: string; path: PathCollectionLike }>,
): Map<string, string[]> {
  const edgeOccupants = new Map<string, string[]>();
  for (const { id, path } of items) {
    path.features.forEach((feature, featureIndex) => {
      if (feature.geometry.type !== 'LineString') return;
      const { key } = canonicalSegmentKey(feature.geometry.coordinates as Array<[number, number]>);
      if (!key) return;
      const list = edgeOccupants.get(key) ?? [];
      list.push(traversalToken(id, featureIndex));
      edgeOccupants.set(key, list);
    });
  }
  return edgeOccupants;
}

/** Maximum occupant count across all edges of a path (used to thin stroke weight in dense bundles). */
export function computeMaxEdgeOccupancy(
  path: PathCollectionLike | null | undefined,
  edgeOccupants: Map<string, string[]>,
): number {
  if (!path) return 1;
  let max = 1;
  for (const feature of path.features) {
    if (feature.geometry.type !== 'LineString') continue;
    const { key } = canonicalSegmentKey(feature.geometry.coordinates as Array<[number, number]>);
    if (!key) continue;
    const count = edgeOccupants.get(key)?.length ?? 1;
    if (count > max) max = count;
  }
  return max;
}

export function computeSpreadSignature(
  id: string,
  path: PathCollectionLike | null | undefined,
  edgeOccupants: Map<string, string[]>,
  spreadRoutes: boolean,
  zoom = FALLBACK_ZOOM,
): string {
  if (!spreadRoutes || !path) return 'off';
  const parts: string[] = [];
  path.features.forEach((feature, featureIndex) => {
    if (feature.geometry.type !== 'LineString') return;
    const { key } = canonicalSegmentKey(feature.geometry.coordinates as Array<[number, number]>);
    if (!key) return;
    const occupants = edgeOccupants.get(key);
    if (!occupants || occupants.length <= 1) return;
    const slotIndex = occupants.indexOf(traversalToken(id, featureIndex));
    if (slotIndex >= 0) parts.push(`${featureIndex}:${key}:${slotIndex}/${occupants.length}`);
  });
  if (parts.length === 0) return 'none';
  return `z=${zoom.toFixed(1)}|${parts.join('|')}`;
}

/**
 * Applies continuous parallel spreading along shared edges and single-path reversals.
 * Intermediate shared nodes use clamped miter joins so parallel lanes flow smoothly like a transit map,
 * while starts, ends, forks, and reversal turnarounds anchor cleanly to the graph nodes.
 */
export function applySpreadOffset<C extends PathCollectionLike>(
  rawPath: C,
  id: string,
  edgeOccupants: Map<string, string[]>,
  spreadRoutes: boolean,
  zoom = FALLBACK_ZOOM,
): C {
  if (!spreadRoutes) return rawPath;

  const features = rawPath.features;
  const segments = features.map((feature, featureIndex) => {
    if (feature.geometry.type !== 'LineString') return null;
    const coords = feature.geometry.coordinates as Array<[number, number]>;
    if (coords.length < 2) return null;
    const { key: edgeKey, reversed } = canonicalSegmentKey(coords);
    const occupants = edgeOccupants.get(edgeKey);
    let travelOffset = 0;
    if (occupants && occupants.length > 1) {
      const slotIndex = occupants.indexOf(traversalToken(id, featureIndex));
      if (slotIndex >= 0) {
        const meanLat = (coords[0][1] + coords[coords.length - 1][1]) / 2;
        const spacingMeters = computeAdaptiveLaneSpacingMeters(occupants.length, meanLat, zoom);
        const canonicalOffset = (slotIndex - (occupants.length - 1) / 2) * spacingMeters;
        travelOffset = reversed ? -canonicalOffset : canonicalOffset;
      }
    }
    return { coords, travelOffset };
  });

  // Precompute continuous miter-join vertices between consecutive offset segments
  const startOverrides: Array<LngLat | undefined> = new Array(features.length).fill(undefined);
  const endOverrides: Array<LngLat | undefined> = new Array(features.length).fill(undefined);

  for (let i = 0; i < segments.length - 1; i += 1) {
    const curr = segments[i];
    const next = segments[i + 1];
    if (!curr || !next) continue;
    if (Math.abs(curr.travelOffset) < 0.01 || Math.abs(next.travelOffset) < 0.01) continue;
    const currEnd = curr.coords[curr.coords.length - 1];
    const nextStart = next.coords[0];
    if (!sameEndpoint(currEnd, nextStart)) continue;

    const prevPoint = curr.coords[curr.coords.length - 2];
    const nextPoint = next.coords[1];
    const join = computeOffsetMiterJoin(prevPoint, currEnd, nextPoint, curr.travelOffset, next.travelOffset);
    if (join) {
      endOverrides[i] = join;
      startOverrides[i + 1] = join;
    }
  }

  return {
    ...rawPath,
    features: features.map((feature, index) => {
      const seg = segments[index];
      if (!seg) return feature;
      if (Math.abs(seg.travelOffset) < 0.01 && !startOverrides[index] && !endOverrides[index]) {
        return feature;
      }
      return {
        ...feature,
        geometry: {
          ...feature.geometry,
          coordinates: offsetPolylineSegment(seg.coords, {
            offsetMeters: seg.travelOffset,
            startPoint: startOverrides[index],
            endPoint: endOverrides[index],
          }),
        },
      };
    }),
  };
}

function segmentApproxMeters(a: LngLat, b: LngLat): number {
  const meanLatRad = ((a[1] + b[1]) / 2) * (Math.PI / 180);
  const dx = (b[0] - a[0]) * 111_320 * Math.max(0.1, Math.cos(meanLatRad));
  const dy = (b[1] - a[1]) * 111_320;
  return Math.hypot(dx, dy);
}

export function addPathDirectionArrows(
  displayPath: PathCollectionLike,
  color: string,
  targetGroup: L.LayerGroup,
): void {
  const total = displayPath.features.length;
  const stride = Math.max(1, Math.ceil(total / 6));
  displayPath.features.forEach((feature, index) => {
    if (feature.geometry.type !== 'LineString' || (index % stride !== 0 && index !== total - 1)) {
      return;
    }
    const coordinates = feature.geometry.coordinates as Array<[number, number]>;
    if (coordinates.length < 2) return;
    const mid = Math.max(1, Math.floor(coordinates.length / 2));
    const prev = coordinates[mid - 1];
    const point = coordinates[mid];
    if (segmentApproxMeters(prev, point) < 6 && index !== total - 1) return;
    const midLng = (prev[0] + point[0]) / 2;
    const midLat = (prev[1] + point[1]) / 2;
    const angle = segmentScreenAngleDegrees([prev[0], prev[1]], [point[0], point[1]]);
    L.marker([midLat, midLng], {
      interactive: false,
      icon: L.divIcon({
        className: 'path-direction',
        html: `<svg width="12" height="12" viewBox="0 0 12 12" style="display:block;transform:rotate(${angle.toFixed(1)}deg)" aria-hidden="true"><path d="M3 2.25L8.75 6L3 9.75" fill="none" stroke="#ffffff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M3 2.25L8.75 6L3 9.75" fill="none" stroke="${color}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
        iconSize: [12, 12],
        iconAnchor: [6, 6],
      }),
    }).addTo(targetGroup);
  });
}

export interface StyledPathOverlayOptions {
  color: string;
  weight?: number;
  opacity?: number;
  dashArray?: string;
  haloWeight?: number;
  haloOpacity?: number;
  haloGroup?: L.LayerGroup;
  tooltip?: string;
  onClick(event: L.LeafletMouseEvent): void;
}

export function addStyledPathOverlay(
  displayPath: PathCollectionLike,
  options: StyledPathOverlayOptions,
  targetGroup: L.LayerGroup,
): L.GeoJSON[] {
  const halo = L.geoJSON(displayPath as never, {
    style: {
      color: '#fff',
      weight: options.haloWeight ?? 8.5,
      opacity: options.haloOpacity ?? 0.9,
      lineCap: 'round',
      lineJoin: 'round',
    },
    interactive: false,
  }).addTo(options.haloGroup ?? targetGroup);
  const pathLayer = L.geoJSON(displayPath as never, {
    style: {
      color: options.color,
      weight: options.weight ?? 5,
      opacity: options.opacity ?? 0.95,
      dashArray: options.dashArray,
      lineCap: 'round',
      lineJoin: 'round',
    },
    onEachFeature: (_feature, layer) => {
      if (options.tooltip) {
        layer.bindTooltip(options.tooltip, { sticky: true, direction: 'top', offset: [0, -8] });
      }
      layer.on('click', options.onClick);
    },
  }).addTo(targetGroup);
  addPathDirectionArrows(displayPath, options.color, targetGroup);
  return [halo, pathLayer];
}

export function fitGeoJsonEntries<T>(
  map: L.Map,
  entries: Map<string, T>,
  focusKey: string | undefined,
  getGeoJson: (entry: T) => unknown,
  maxZoom: { single: number; all: number },
): void {
  const selected = focusKey && entries.has(focusKey) ? [entries.get(focusKey)!] : [...entries.values()];
  let minLat = Infinity;
  let maxLat = -Infinity;
  let minLng = Infinity;
  let maxLng = -Infinity;
  for (const entry of selected) {
    const collection = getGeoJson(entry) as PathCollectionLike | null | undefined;
    if (!collection?.features) continue;
    for (const feature of collection.features) {
      if (feature.geometry.type === 'Point') {
        const [lng, lat] = feature.geometry.coordinates as [number, number];
        if (lat < minLat) minLat = lat;
        if (lat > maxLat) maxLat = lat;
        if (lng < minLng) minLng = lng;
        if (lng > maxLng) maxLng = lng;
      } else if (feature.geometry.type === 'LineString') {
        const coords = feature.geometry.coordinates as Array<[number, number]>;
        for (let i = 0; i < coords.length; i += 1) {
          const [lng, lat] = coords[i];
          if (lat < minLat) minLat = lat;
          if (lat > maxLat) maxLat = lat;
          if (lng < minLng) minLng = lng;
          if (lng > maxLng) maxLng = lng;
        }
      }
    }
  }
  if (minLat <= maxLat && minLng <= maxLng) {
    map.invalidateSize({ animate: false, pan: false });
    map.fitBounds(
      [
        [minLat, minLng],
        [maxLat, maxLng],
      ],
      { padding: [55, 55], maxZoom: focusKey ? maxZoom.single : maxZoom.all },
    );
  }
}
