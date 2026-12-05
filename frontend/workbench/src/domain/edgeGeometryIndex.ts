import type { GeoJsonFeatureCollection } from '@/api/types';

export type CompactEdgeTuple = [string, string, number];

export interface EdgeFeatureLike {
  geometry: {
    type: 'LineString';
    coordinates: Array<[number, number]>;
  };
  properties: {
    u: string | number;
    v: string | number;
    key: number;
  };
}

export interface EdgeCollectionLike {
  features: ReadonlyArray<EdgeFeatureLike>;
}

export type EdgeGeometryIndex = Map<string, Array<[number, number]>>;

export function directedEdgeKey(u: string | number, v: string | number, key: number): string {
  return `${String(u)}|${String(v)}|${key}`;
}

/**
 * Builds a bidirectional lookup from directed edge `(u, v, key)` to oriented `[lng, lat][]` coordinates.
 * Reversed traversals `(v, u, key)` store a pre-reversed coordinate array for zero-copy reuse.
 */
export function buildEdgeGeometryIndex(edges: EdgeCollectionLike | null | undefined): EdgeGeometryIndex {
  const index: EdgeGeometryIndex = new Map();
  if (!edges) return index;
  for (const feature of edges.features) {
    const coords = feature.geometry.coordinates;
    if (coords.length < 2) continue;
    const { u, v, key } = feature.properties;
    index.set(directedEdgeKey(u, v, key), coords);
    const reverseKey = directedEdgeKey(v, u, key);
    if (!index.has(reverseKey)) {
      index.set(reverseKey, [...coords].reverse());
    }
  }
  return index;
}

/**
 * Reconstructs a `GeoJsonFeatureCollection` for a path from compact `(u, v, key)` edge tuples
 * using the already-loaded airport graph geometry.
 */
export function buildPathFeatureCollectionFromEdges(
  edges: ReadonlyArray<CompactEdgeTuple>,
  index: EdgeGeometryIndex,
  flightKey?: string | null,
): GeoJsonFeatureCollection {
  const features: GeoJsonFeatureCollection['features'] = [];
  for (let sequence = 0; sequence < edges.length; sequence += 1) {
    const [u, v, key] = edges[sequence];
    const coords = index.get(directedEdgeKey(u, v, key));
    if (!coords || coords.length < 2) continue;
    features.push({
      type: 'Feature',
      geometry: {
        type: 'LineString',
        coordinates: coords,
      },
      properties: {
        kind: 'path_edge',
        sequence,
        flight_key: flightKey ?? null,
        u,
        v,
        key,
        edge_id: { u, v, key },
      },
    });
  }
  return { type: 'FeatureCollection', features };
}

/**
 * Reconstructs a lightweight flight `GeoJsonFeatureCollection` containing only the
 * trajectory polyline and optional origin point (omitting hundreds of per-observation points).
 */
export function buildFlightFeatureCollectionFromCompact(
  trajectory: ReadonlyArray<[number, number]>,
  origin: [number, number] | null | undefined,
  flightKey: string,
): GeoJsonFeatureCollection {
  const features: GeoJsonFeatureCollection['features'] = [];
  if (trajectory.length >= 2) {
    features.push({
      type: 'Feature',
      geometry: {
        type: 'LineString',
        coordinates: trajectory as Array<[number, number]>,
      },
      properties: {
        kind: 'trajectory',
        flight_key: flightKey,
        observation_count: trajectory.length,
      },
    });
  }
  const startPoint = origin ?? (trajectory.length > 0 ? trajectory[0] : null);
  if (startPoint) {
    features.push({
      type: 'Feature',
      geometry: {
        type: 'Point',
        coordinates: startPoint,
      },
      properties: {
        kind: 'observation',
        sequence: 0,
        flight_key: flightKey,
      },
    });
  }
  return { type: 'FeatureCollection', features };
}

function sameCoord(a: [number, number], b: [number, number]): boolean {
  return Math.abs(a[0] - b[0]) < 1e-7 && Math.abs(a[1] - b[1]) < 1e-7;
}

/**
 * Flattens a multi-edge path `FeatureCollection` into contiguous `[lng, lat][]` polyline(s),
 * merging consecutive connected edges into a single polyline for fast WebGL rendering.
 */
export function flattenPathCoordinates(
  collection: { features: ReadonlyArray<{ geometry: { type: string; coordinates: unknown } }> } | null | undefined,
): Array<Array<[number, number]>> {
  if (!collection) return [];
  const polylines: Array<Array<[number, number]>> = [];
  let current: Array<[number, number]> | null = null;

  for (const feature of collection.features) {
    if (feature.geometry.type !== 'LineString') continue;
    const coords = feature.geometry.coordinates as Array<[number, number]>;
    if (coords.length < 2) continue;

    if (current && sameCoord(current[current.length - 1], coords[0])) {
      for (let i = 1; i < coords.length; i += 1) {
        current.push(coords[i]);
      }
    } else {
      current = coords.slice();
      polylines.push(current);
    }
  }
  return polylines;
}
