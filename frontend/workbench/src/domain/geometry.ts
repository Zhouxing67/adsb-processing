export type LngLat = readonly [number, number];

/**
 * Returns the CSS clockwise rotation angle in degrees for a right-pointing arrow (`▶`),
 * accounting for Mercator longitude scaling at the segment's midpoint latitude.
 * 0° = East, -90° = North, 90° = South, ±180° = West.
 */
export function segmentScreenAngleDegrees(from: LngLat, to: LngLat): number {
  const meanLatRad = ((from[1] + to[1]) / 2) * (Math.PI / 180);
  const dx = (to[0] - from[0]) * Math.cos(meanLatRad);
  const dy = -(to[1] - from[1]);
  if (dx === 0 && dy === 0) return 0;
  const angle = (Math.atan2(dy, dx) * 180) / Math.PI;
  return Object.is(angle, -0) ? 0 : angle;
}

const METERS_PER_DEG_LAT = 111_320;

function coordKey(point: LngLat): string {
  return `${point[0].toFixed(6)},${point[1].toFixed(6)}`;
}

/**
 * Returns an undirected canonical key for a polyline segment and whether the segment's
 * orientation is reversed relative to the canonical direction (start <= end lexicographically).
 */
export function canonicalSegmentKey(coordinates: ReadonlyArray<LngLat>): { key: string; reversed: boolean } {
  if (coordinates.length < 2) return { key: '', reversed: false };
  const a = coordKey(coordinates[0]);
  const b = coordKey(coordinates[coordinates.length - 1]);
  return a <= b ? { key: `${a}|${b}`, reversed: false } : { key: `${b}|${a}`, reversed: true };
}

export interface PolylineOffsetOptions {
  /** Signed left-normal offset in meters along the travel direction of the segment. */
  offsetMeters: number;
  /** Optional explicit start point override (e.g. miter join with previous shared edge). */
  startPoint?: LngLat;
  /** Optional explicit end point override (e.g. miter join with next shared edge). */
  endPoint?: LngLat;
}

/**
 * Computes a clamped miter-join vertex between two consecutive directed segments
 * meeting at `vertex`, with travel-direction left-normal offsets `offsetA` and `offsetB` (meters).
 * Returns `null` for sharp reversals (U-turns) where the path should meet at the graph node.
 */
export function computeOffsetMiterJoin(
  prevPoint: LngLat,
  vertex: LngLat,
  nextPoint: LngLat,
  offsetA: number,
  offsetB: number,
): [number, number] | null {
  const meanLatRad = vertex[1] * (Math.PI / 180);
  const metersPerDegLng = METERS_PER_DEG_LAT * Math.max(0.1, Math.cos(meanLatRad));
  const ax = (vertex[0] - prevPoint[0]) * metersPerDegLng;
  const ay = (vertex[1] - prevPoint[1]) * METERS_PER_DEG_LAT;
  const bx = (nextPoint[0] - vertex[0]) * metersPerDegLng;
  const by = (nextPoint[1] - vertex[1]) * METERS_PER_DEG_LAT;
  const lenA = Math.hypot(ax, ay);
  const lenB = Math.hypot(bx, by);
  if (lenA < 1e-6 || lenB < 1e-6) return null;

  const uxA = ax / lenA;
  const uyA = ay / lenA;
  const uxB = bx / lenB;
  const uyB = by / lenB;

  // U-turn / reversal: keep the turnaround vertex pinned to the graph node
  if (uxA * uxB + uyA * uyB < -0.85) return null;

  const nAx = -uyA;
  const nAy = uxA;
  const nBx = -uyB;
  const nBy = uxB;

  const cross = uxA * uyB - uyA * uxB;
  let dxMeters: number;
  let dyMeters: number;

  if (Math.abs(cross) < 1e-3) {
    const avg = (offsetA + offsetB) / 2;
    dxMeters = nAx * avg;
    dyMeters = nAy * avg;
  } else {
    // Intersect P1 + t * uA = P2 + s * uB where P1 = nA * offsetA, P2 = nB * offsetB
    const rx = nBx * offsetB - nAx * offsetA;
    const ry = nBy * offsetB - nAy * offsetA;
    const t = (rx * uyB - ry * uxB) / cross;
    dxMeters = nAx * offsetA + t * uxA;
    dyMeters = nAy * offsetA + t * uyA;
  }

  const maxOffset = Math.max(Math.abs(offsetA), Math.abs(offsetB));
  const miterLen = Math.hypot(dxMeters, dyMeters);
  const maxMiter = Math.max(0.5, maxOffset * 2.2);
  if (miterLen > maxMiter && miterLen > 1e-6) {
    const scale = maxMiter / miterLen;
    dxMeters *= scale;
    dyMeters *= scale;
  }

  return [
    vertex[0] + dxMeters / metersPerDegLng,
    vertex[1] + dyMeters / METERS_PER_DEG_LAT,
  ];
}

/**
 * Offsets a polyline along its travel-direction left normal by `offsetMeters`.
 * When `startPoint` / `endPoint` are supplied (continuous shared chains), endpoints stay
 * seamlessly joined to adjacent offset edges; otherwise they taper cleanly back to the node.
 */
export function offsetPolylineSegment(
  coordinates: ReadonlyArray<LngLat>,
  { offsetMeters, startPoint, endPoint }: PolylineOffsetOptions,
): Array<[number, number]> {
  if (coordinates.length < 2) {
    return coordinates.map(([lng, lat]) => [lng, lat]);
  }
  const hasOffset = Math.abs(offsetMeters) >= 0.01;
  if (!hasOffset && !startPoint && !endPoint) {
    return coordinates.map(([lng, lat]) => [lng, lat]);
  }

  const first = coordinates[0];
  const last = coordinates[coordinates.length - 1];
  const meanLatRad = ((first[1] + last[1]) / 2) * (Math.PI / 180);
  const metersPerDegLng = METERS_PER_DEG_LAT * Math.max(0.1, Math.cos(meanLatRad));

  const shift = (point: LngLat, from: LngLat, to: LngLat): [number, number] => {
    if (!hasOffset) return [point[0], point[1]];
    const dx = (to[0] - from[0]) * metersPerDegLng;
    const dy = (to[1] - from[1]) * METERS_PER_DEG_LAT;
    const len = Math.hypot(dx, dy);
    if (len < 1e-6) return [point[0], point[1]];
    const nx = -dy / len;
    const ny = dx / len;
    return [
      point[0] + (nx * offsetMeters) / metersPerDegLng,
      point[1] + (ny * offsetMeters) / METERS_PER_DEG_LAT,
    ];
  };

  const resolvedStart: [number, number] = startPoint ? [startPoint[0], startPoint[1]] : [first[0], first[1]];
  const resolvedEnd: [number, number] = endPoint ? [endPoint[0], endPoint[1]] : [last[0], last[1]];

  if (coordinates.length === 2) {
    if (!hasOffset) return [resolvedStart, resolvedEnd];
    const segLenMeters = Math.hypot(
      (last[0] - first[0]) * metersPerDegLng,
      (last[1] - first[1]) * METERS_PER_DEG_LAT,
    );
    // Keep taper proportional and gentle; if both ends are miter-joined, just draw a straight parallel line!
    if (startPoint && endPoint) {
      return [resolvedStart, resolvedEnd];
    }
    const taperFraction = segLenMeters > 1e-3
      ? Math.min(0.28, Math.max(0.12, (Math.abs(offsetMeters) * 1.4) / segLenMeters))
      : 0.2;
    const points: Array<[number, number]> = [resolvedStart];
    if (!startPoint) {
      const p1: LngLat = [
        first[0] + (last[0] - first[0]) * taperFraction,
        first[1] + (last[1] - first[1]) * taperFraction,
      ];
      points.push(shift(p1, first, last));
    }
    if (!endPoint) {
      const p2: LngLat = [
        first[0] + (last[0] - first[0]) * (1 - taperFraction),
        first[1] + (last[1] - first[1]) * (1 - taperFraction),
      ];
      points.push(shift(p2, first, last));
    }
    points.push(resolvedEnd);
    return points;
  }

  return coordinates.map((point, index) => {
    if (index === 0) return resolvedStart;
    if (index === coordinates.length - 1) return resolvedEnd;
    return shift(point, coordinates[index - 1], coordinates[index + 1]);
  });
}

export interface ConnectedEdgeAngleInput {
  u: string;
  v: string;
  coordinates: ReadonlyArray<LngLat>;
}

export interface ConnectedEdgeAngleResult {
  sharedNodeId: string;
  interiorDegrees: number;
  turnDegrees: number;
}

function outwardTangent(coordinates: ReadonlyArray<LngLat>, anchor: LngLat): [number, number] | null {
  if (coordinates.length < 2) return null;
  const distSq = (p: LngLat) => (p[0] - anchor[0]) ** 2 + (p[1] - anchor[1]) ** 2;
  const ordered =
    distSq(coordinates[0]) <= distSq(coordinates[coordinates.length - 1])
      ? coordinates
      : [...coordinates].reverse();
  const origin = ordered[0];
  const cosLat = Math.max(0.1, Math.cos(origin[1] * (Math.PI / 180)));
  for (let i = 1; i < ordered.length; i += 1) {
    const dx = (ordered[i][0] - origin[0]) * cosLat;
    const dy = ordered[i][1] - origin[1];
    if (dx * dx + dy * dy > 1e-16) return [dx, dy];
  }
  return null;
}

/** Return the outward azimuth in radians [-pi, pi] from `anchor` along `coordinates`. */
export function outwardAzimuthRadians(coordinates: ReadonlyArray<LngLat>, anchor: LngLat): number {
  const vec = outwardTangent(coordinates, anchor);
  if (!vec) return 0;
  return Math.atan2(vec[1], vec[0]);
}

export function computeConnectedEdgesAngles(
  edgeA: ConnectedEdgeAngleInput,
  edgeB: ConnectedEdgeAngleInput,
  nodePositions: ReadonlyMap<string, LngLat>,
): ConnectedEdgeAngleResult[] {
  const endsB = new Set([edgeB.u, edgeB.v]);
  const sharedNodes = [...new Set([edgeA.u, edgeA.v].filter(id => endsB.has(id)))];
  return sharedNodes.flatMap(sharedNodeId => {
    const anchor = nodePositions.get(sharedNodeId);
    if (!anchor) return [];
    const vecA = outwardTangent(edgeA.coordinates, anchor);
    const vecB = outwardTangent(edgeB.coordinates, anchor);
    if (!vecA || !vecB) return [];
    const cosine = Math.max(
      -1,
      Math.min(1, (vecA[0] * vecB[0] + vecA[1] * vecB[1]) / (Math.hypot(...vecA) * Math.hypot(...vecB))),
    );
    const interior = (Math.acos(cosine) * 180) / Math.PI;
    return [{
      sharedNodeId,
      interiorDegrees: Math.round(interior * 10) / 10,
      turnDegrees: Math.round((180 - interior) * 10) / 10,
    }];
  });
}

export interface GeoBounds {
  minLng: number;
  maxLng: number;
  minLat: number;
  maxLat: number;
}

function segmentIntersectsBounds(a: LngLat, b: LngLat, bounds: GeoBounds): boolean {
  let t0 = 0;
  let t1 = 1;
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const checks: Array<[number, number]> = [
    [-dx, a[0] - bounds.minLng],
    [dx, bounds.maxLng - a[0]],
    [-dy, a[1] - bounds.minLat],
    [dy, bounds.maxLat - a[1]],
  ];
  for (const [p, q] of checks) {
    if (p === 0) {
      if (q < 0) return false;
    } else {
      const ratio = q / p;
      if (p < 0) {
        if (ratio > t1) return false;
        if (ratio > t0) t0 = ratio;
      } else {
        if (ratio < t0) return false;
        if (ratio < t1) t1 = ratio;
      }
    }
  }
  return t0 <= t1;
}

/** Return true if any vertex or segment of `coordinates` intersects `bounds`. */
export function lineIntersectsBounds(
  coordinates: ReadonlyArray<LngLat>,
  bounds: GeoBounds,
): boolean {
  if (coordinates.length === 0) return false;
  if (coordinates.length === 1) {
    const [lng, lat] = coordinates[0];
    return lng >= bounds.minLng && lng <= bounds.maxLng && lat >= bounds.minLat && lat <= bounds.maxLat;
  }
  for (let i = 0; i < coordinates.length - 1; i += 1) {
    if (segmentIntersectsBounds(coordinates[i], coordinates[i + 1], bounds)) {
      return true;
    }
  }
  return false;
}

/** Project `point` onto the nearest location along `coordinates` using local Mercator-like scaling. */
export function nearestPointOnPolyline(
  point: LngLat,
  coordinates: ReadonlyArray<LngLat>,
): [number, number] {
  if (coordinates.length === 0) return [point[0], point[1]];
  if (coordinates.length === 1) return [coordinates[0][0], coordinates[0][1]];
  const cosLat = Math.cos((point[1] * Math.PI) / 180);
  let bestLng = coordinates[0][0];
  let bestLat = coordinates[0][1];
  let bestDistSq = Number.POSITIVE_INFINITY;

  for (let i = 0; i < coordinates.length - 1; i += 1) {
    const [ax, ay] = coordinates[i];
    const [bx, by] = coordinates[i + 1];
    const dx = (bx - ax) * cosLat;
    const dy = by - ay;
    const lenSq = dx * dx + dy * dy;
    let t = 0;
    if (lenSq > 0) {
      t = ((point[0] - ax) * cosLat * dx + (point[1] - ay) * dy) / lenSq;
      t = Math.max(0, Math.min(1, t));
    }
    const px = ax + (bx - ax) * t;
    const py = ay + (by - ay) * t;
    const ddx = (point[0] - px) * cosLat;
    const ddy = point[1] - py;
    const distSq = ddx * ddx + ddy * ddy;
    if (distSq < bestDistSq) {
      bestDistSq = distSq;
      bestLng = px;
      bestLat = py;
    }
  }
  return [bestLng, bestLat];
}

/**
 * Rounds sharp interior corners of a `[lng, lat][]` polyline using quadratic Bézier fillets
 * so taxiway paths follow realistic aircraft turning arcs rather than rigid graph kinks.
 */
export function filletPolyline(
  coordinates: ReadonlyArray<LngLat>,
  radiusMeters = 10,
  arcSegments = 4,
): Array<[number, number]> {
  if (coordinates.length < 3 || radiusMeters <= 0 || arcSegments < 1) {
    return coordinates.map(([lng, lat]) => [lng, lat]);
  }
  const result: Array<[number, number]> = [[coordinates[0][0], coordinates[0][1]]];
  for (let i = 1; i < coordinates.length - 1; i += 1) {
    const prev = coordinates[i - 1];
    const curr = coordinates[i];
    const next = coordinates[i + 1];
    const metersPerDegLng = METERS_PER_DEG_LAT * Math.max(0.1, Math.cos(curr[1] * (Math.PI / 180)));
    const inDx = (prev[0] - curr[0]) * metersPerDegLng;
    const inDy = (prev[1] - curr[1]) * METERS_PER_DEG_LAT;
    const outDx = (next[0] - curr[0]) * metersPerDegLng;
    const outDy = (next[1] - curr[1]) * METERS_PER_DEG_LAT;
    const inLen = Math.hypot(inDx, inDy);
    const outLen = Math.hypot(outDx, outDy);
    if (inLen < 1.5 || outLen < 1.5) {
      result.push([curr[0], curr[1]]);
      continue;
    }
    const cosAngle = Math.max(-1, Math.min(1, (inDx * outDx + inDy * outDy) / (inLen * outLen)));
    const interiorDeg = (Math.acos(cosAngle) * 180) / Math.PI;
    // Skip nearly straight segments (>170°) or hairpin reversals (<12°).
    if (interiorDeg > 170 || interiorDeg < 12) {
      result.push([curr[0], curr[1]]);
      continue;
    }
    const cut = Math.min(radiusMeters, inLen * 0.42, outLen * 0.42);
    const tIn = cut / inLen;
    const tOut = cut / outLen;
    const pInLng = curr[0] + (prev[0] - curr[0]) * tIn;
    const pInLat = curr[1] + (prev[1] - curr[1]) * tIn;
    const pOutLng = curr[0] + (next[0] - curr[0]) * tOut;
    const pOutLat = curr[1] + (next[1] - curr[1]) * tOut;

    for (let s = 0; s <= arcSegments; s += 1) {
      const t = s / arcSegments;
      const omt = 1 - t;
      result.push([
        omt * omt * pInLng + 2 * omt * t * curr[0] + t * t * pOutLng,
        omt * omt * pInLat + 2 * omt * t * curr[1] + t * t * pOutLat,
      ]);
    }
  }
  const last = coordinates[coordinates.length - 1];
  result.push([last[0], last[1]]);
  return result;
}
