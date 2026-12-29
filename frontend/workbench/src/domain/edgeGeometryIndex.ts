interface GeometryFeatureCollection {
  type: 'FeatureCollection';
  features: Array<{
    type: 'Feature';
    geometry: EdgeFeatureLike['geometry'] | NodeFeatureLike['geometry'];
    properties: Record<string, unknown>;
  }>;
}

type CompactEdgeTuple = [string, string, number];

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

interface NodeFeatureLike {
  geometry: {
    type: 'Point';
    coordinates: [number, number];
  };
  properties: {
    id: string | number;
  };
}

export interface NodeCollectionLike {
  features: ReadonlyArray<NodeFeatureLike>;
}

export type EdgeGeometryIndex = Map<string, Array<[number, number]>>;

function directedEdgeKey(u: string | number, v: string | number, key: number): string {
  return `${String(u)}|${String(v)}|${key}`;
}

function coordDist(a: [number, number], b: [number, number]): number {
  return Math.hypot(a[0] - b[0], a[1] - b[1]);
}

/**
 * Builds a bidirectional lookup from directed edge `(u, v, key)` to oriented `[lng, lat][]` coordinates.
 * When `nodes` are supplied, stored coordinates are verified against endpoint node positions so
 * reversed undirected graph geometries are oriented cleanly along `u -> v` (and `v -> u` in reverse).
 */
export function buildEdgeGeometryIndex(
  edges: EdgeCollectionLike | null | undefined,
  nodes?: NodeCollectionLike | null,
): EdgeGeometryIndex {
  const index: EdgeGeometryIndex = new Map();
  if (!edges) return index;
  const nodePositions = new Map<string, [number, number]>();
  if (nodes) {
    for (const node of nodes.features) {
      nodePositions.set(String(node.properties.id), node.geometry.coordinates);
    }
  }
  for (const feature of edges.features) {
    const coords = feature.geometry.coordinates;
    if (coords.length < 2) continue;
    const { u, v, key } = feature.properties;
    let forward = coords;
    let reversed: Array<[number, number]> | null = null;
    const uPos = nodePositions.get(String(u));
    const vPos = nodePositions.get(String(v));
    if (uPos && vPos) {
      const start = coords[0];
      const end = coords[coords.length - 1];
      const dForward = coordDist(start, uPos) + coordDist(end, vPos);
      const dReverse = coordDist(start, vPos) + coordDist(end, uPos);
      if (dReverse < dForward) {
        forward = [...coords].reverse();
        reversed = coords;
      }
    }
    index.set(directedEdgeKey(u, v, key), forward);
    const reverseKey = directedEdgeKey(v, u, key);
    if (!index.has(reverseKey)) {
      index.set(reverseKey, reversed ?? [...forward].reverse());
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
): GeometryFeatureCollection {
  const features: GeometryFeatureCollection['features'] = [];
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
): GeometryFeatureCollection {
  const features: GeometryFeatureCollection['features'] = [];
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

/**
 * Returns every observation `[lng, lat]` point for a flight trajectory, falling back to
 * the `LineString` vertices when a compact batch flight omits per-observation `Point` features.
 */
export function extractFlightObservationCoords(
  collection: { features: ReadonlyArray<{ geometry: { type: string; coordinates: unknown } }> } | null | undefined,
): Array<[number, number]> {
  if (!collection) return [];
  const points: Array<[number, number]> = [];
  let lineCoords: Array<[number, number]> | null = null;
  for (const feature of collection.features) {
    if (feature.geometry.type === 'Point') {
      points.push(feature.geometry.coordinates as [number, number]);
    } else if (feature.geometry.type === 'LineString' && lineCoords === null) {
      lineCoords = feature.geometry.coordinates as Array<[number, number]>;
    }
  }
  if (points.length > 1) return points;
  if (lineCoords && lineCoords.length > 1) return lineCoords;
  return points;
}

function sameCoord(a: [number, number], b: [number, number]): boolean {
  return Math.abs(a[0] - b[0]) < 1e-7 && Math.abs(a[1] - b[1]) < 1e-7;
}

/**
 * Stitches compact `(u, v, key)` edge tuples into a single contiguous `[lng, lat][]` polyline
 * using the loaded airport graph geometry index.
 */
export function buildPolylineFromEdges(
  edges: ReadonlyArray<CompactEdgeTuple>,
  index: EdgeGeometryIndex,
): Array<[number, number]> {
  const result: Array<[number, number]> = [];
  for (const [u, v, key] of edges) {
    const coords = index.get(directedEdgeKey(u, v, key));
    if (!coords || coords.length < 2) continue;
    if (result.length > 0 && sameCoord(result[result.length - 1], coords[0])) {
      for (let i = 1; i < coords.length; i += 1) result.push(coords[i]);
    } else {
      for (let i = 0; i < coords.length; i += 1) result.push(coords[i]);
    }
  }
  return result;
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
