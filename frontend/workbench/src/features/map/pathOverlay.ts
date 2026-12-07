import type { LngLat } from '@/domain/geometry';
import {
  canonicalSegmentKey,
  computeOffsetMiterJoin,
  offsetPolylineSegment,
} from '@/domain/geometry';
import {
  createEmptyBounds,
  extendBoundsWithGeometry,
  isValidBounds,
  type GeoBounds2D,
} from './deckViewport';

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
const BASE_LANE_SPACING_PX = 5.0;
const MAX_BUNDLE_WIDTH_PX = 18;
const FALLBACK_ZOOM = 17.5;

/** Visible path count at which parallel lane spreading switches to aggregated flow corridors. */
export const FLOW_CORRIDOR_THRESHOLD = 6;
export const BULK_TRAFFIC_THRESHOLD = 30;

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

export interface FlowCorridorEdge {
  edgeKey: string;
  coordinates: Array<[number, number]>;
  count: number;
  forwardCount: number;
  reverseCount: number;
  primaryKey: string;
}

/**
 * Aggregates visible paths by undirected graph edge into flow corridors so dense overlays
 * render clean frequency-weighted trunk/branch bands instead of tangled parallel ribbons.
 */
export function buildFlowCorridorEdges(
  items: Array<{ id: string; path: PathCollectionLike }>,
): { edges: FlowCorridorEdge[]; maxCount: number } {
  const buckets = new Map<
    string,
    {
      forwardCoords: Array<[number, number]>;
      forwardCount: number;
      reverseCount: number;
      routeIds: Set<string>;
      primaryKey: string;
    }
  >();

  for (const { id, path } of items) {
    for (const feature of path.features) {
      if (feature.geometry.type !== 'LineString') continue;
      const coords = feature.geometry.coordinates as Array<[number, number]>;
      if (coords.length < 2) continue;
      const { key, reversed } = canonicalSegmentKey(coords);
      if (!key) continue;
      let bucket = buckets.get(key);
      if (!bucket) {
        bucket = {
          forwardCoords: reversed ? [...coords].reverse() : coords.slice(),
          forwardCount: 0,
          reverseCount: 0,
          routeIds: new Set<string>(),
          primaryKey: id,
        };
        buckets.set(key, bucket);
      }
      bucket.routeIds.add(id);
      if (reversed) bucket.reverseCount += 1;
      else bucket.forwardCount += 1;
    }
  }

  const edges: FlowCorridorEdge[] = [];
  let maxCount = 1;
  for (const [edgeKey, bucket] of buckets.entries()) {
    const count = bucket.routeIds.size;
    if (count > maxCount) maxCount = count;
    const dominantReversed = bucket.reverseCount > bucket.forwardCount;
    edges.push({
      edgeKey,
      coordinates: dominantReversed ? [...bucket.forwardCoords].reverse() : bucket.forwardCoords,
      count,
      forwardCount: bucket.forwardCount,
      reverseCount: bucket.reverseCount,
      primaryKey: bucket.primaryKey,
    });
  }
  edges.sort((a, b) => a.count - b.count);
  return { edges, maxCount };
}

function coordKey(coord: [number, number]): string {
  return `${coord[0].toFixed(6)},${coord[1].toFixed(6)}`;
}

/**
 * Merges consecutive same-count, same-primaryKey corridor edges into continuous chains so rounded
 * caps do not create dark overlap beads at intermediate vertices while preserving picking identity.
 */
export function mergeCorridorChains(edges: ReadonlyArray<FlowCorridorEdge>): FlowCorridorEdge[] {
  const byGroup = new Map<string, FlowCorridorEdge[]>();
  for (const edge of edges) {
    const groupKey = `${edge.count}\0${edge.primaryKey}`;
    const group = byGroup.get(groupKey) ?? [];
    group.push(edge);
    byGroup.set(groupKey, group);
  }

  const merged: FlowCorridorEdge[] = [];
  for (const group of byGroup.values()) {
    const outDegree = new Map<string, number>();
    const inDegree = new Map<string, number>();
    const outgoing = new Map<string, number[]>();

    group.forEach((edge, idx) => {
      const startK = coordKey(edge.coordinates[0]);
      const endK = coordKey(edge.coordinates[edge.coordinates.length - 1]);
      outDegree.set(startK, (outDegree.get(startK) ?? 0) + 1);
      inDegree.set(endK, (inDegree.get(endK) ?? 0) + 1);
      const list = outgoing.get(startK) ?? [];
      list.push(idx);
      outgoing.set(startK, list);
    });

    const used = new Array<boolean>(group.length).fill(false);

    const buildChainFrom = (startIdx: number) => {
      used[startIdx] = true;
      const seed = group[startIdx];
      const coords = seed.coordinates.slice();
      let currEndKey = coordKey(coords[coords.length - 1]);

      while (true) {
        if ((inDegree.get(currEndKey) ?? 0) !== 1 || (outDegree.get(currEndKey) ?? 0) !== 1) break;
        const candidates = outgoing.get(currEndKey);
        if (!candidates || candidates.length !== 1) break;
        const nextIdx = candidates[0];
        if (used[nextIdx]) break;
        used[nextIdx] = true;
        const nextCoords = group[nextIdx].coordinates;
        for (let i = 1; i < nextCoords.length; i += 1) {
          coords.push(nextCoords[i]);
        }
        currEndKey = coordKey(coords[coords.length - 1]);
      }

      merged.push({
        ...seed,
        coordinates: coords,
      });
    };

    // Start chains at branch/start vertices first, then handle any remaining closed loops.
    for (let i = 0; i < group.length; i += 1) {
      if (used[i]) continue;
      const startK = coordKey(group[i].coordinates[0]);
      if ((inDegree.get(startK) ?? 0) !== 1 || (outDegree.get(startK) ?? 0) !== 1) {
        buildChainFrom(i);
      }
    }
    for (let i = 0; i < group.length; i += 1) {
      if (!used[i]) buildChainFrom(i);
    }
  }

  merged.sort((a, b) => a.count - b.count);
  return merged;
}

export function computeGeoJsonEntriesBounds<T>(
  entries: Map<string, T>,
  focusKey: string | undefined,
  getGeoJson: (entry: T) => unknown,
): GeoBounds2D | null {
  const selected = focusKey && entries.has(focusKey) ? [entries.get(focusKey)!] : [...entries.values()];
  const bounds = createEmptyBounds();
  for (const entry of selected) {
    const collection = getGeoJson(entry) as PathCollectionLike | null | undefined;
    if (!collection?.features) continue;
    for (const feature of collection.features) {
      extendBoundsWithGeometry(bounds, feature.geometry);
    }
  }
  return isValidBounds(bounds) ? bounds : null;
}
