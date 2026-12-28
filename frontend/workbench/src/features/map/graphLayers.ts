import type { WorkbenchState } from '../../api/types';
import { formatEdgeId } from '../../domain/features';
import {
  AEROWAY_EDGE_COLORS,
  INTERMEDIATE_NODE_COLOR,
  standClusterColor,
  UNCLUSTERED_STAND_COLOR,
} from '../../domain/palette';
import { escapeHtml } from './mapFormatting';

export function formatGraphFeatureTooltip(
  feature: GeoJSON.Feature,
  clusterLabelById?: ReadonlyMap<number, string>,
): string {
  const properties = feature.properties ?? {};
  const node = feature.geometry.type === 'Point';
  const identity = node ? properties.id : formatEdgeId(properties.id);
  const rawClusterId = properties.cluster_id;
  const clusterLabel = rawClusterId != null
    ? (clusterLabelById?.get(Number(rawClusterId)) ?? `机位组 #${rawClusterId}`)
    : null;
  const details = [
    properties.aeroway,
    properties.ref,
    properties.name,
    clusterLabel,
  ].filter(value => value !== null && value !== undefined && value !== '');
  const suffix = details.length ? `<br>${details.map(escapeHtml).join('<br>')}` : '';
  return `<strong>${node ? '节点' : '边'} ${escapeHtml(identity)}</strong>${suffix}`;
}

export type GraphEdgeFeature = WorkbenchState['edges']['features'][number];
export type GraphNodeFeature = WorkbenchState['nodes']['features'][number];

export interface ParkingEndpointNode {
  feature: GraphNodeFeature;
  clusterId: number | null;
}

export interface AirportGraphPartition {
  taxiwayEdges: GraphEdgeFeature[];
  runwayEdges: GraphEdgeFeature[];
  parkingEdges: GraphEdgeFeature[];
  runwayInterfaceNodes: GraphNodeFeature[];
  parkingEndpointNodes: ParkingEndpointNode[];
  intermediateNodes: GraphNodeFeature[];
}

export function resolveParkingColor(clusterId: number | null, clusterMode: boolean): string {
  if (!clusterMode) return AEROWAY_EDGE_COLORS.parking_position;
  return clusterId !== null ? standClusterColor(clusterId) : UNCLUSTERED_STAND_COLOR;
}

export function resolveEdgeColor(
  aeroway: unknown,
  clusterId: number | null,
  clusterMode: boolean,
): string {
  if (aeroway === 'parking_position') {
    return resolveParkingColor(clusterId, clusterMode);
  }
  if (aeroway === 'runway') return AEROWAY_EDGE_COLORS.runway;
  return AEROWAY_EDGE_COLORS.taxiway;
}

export function resolveEdgeWeight(
  aeroway: unknown,
  clusterId: number | null,
  dimmed: boolean,
  clusterMode: boolean,
): number {
  if (dimmed) return aeroway === 'parking_position' ? 2.2 : 1.9;
  if (aeroway === 'runway') return 4.2;
  if (aeroway === 'parking_position') return clusterMode && clusterId !== null ? 3.8 : 3.2;
  return 2.8;
}

export function partitionAirportGraph(
  state: Pick<WorkbenchState, 'nodes' | 'edges'>,
): AirportGraphPartition {
  const taxiwayEdges: GraphEdgeFeature[] = [];
  const runwayEdges: GraphEdgeFeature[] = [];
  const parkingEdges: GraphEdgeFeature[] = [];
  const parkingClusterByNodeId = new Map<string, number | null>();

  for (const edge of state.edges.features) {
    const aeroway = edge.properties.aeroway;
    if (aeroway === 'runway') {
      runwayEdges.push(edge);
    } else if (aeroway === 'parking_position') {
      parkingEdges.push(edge);
      const rawClusterId = edge.properties.cluster_id;
      const clusterId = typeof rawClusterId === 'number' ? rawClusterId : null;
      const uKey = String(edge.properties.u);
      const vKey = String(edge.properties.v);
      if (!parkingClusterByNodeId.has(uKey) || parkingClusterByNodeId.get(uKey) === null) {
        parkingClusterByNodeId.set(uKey, clusterId);
      }
      if (!parkingClusterByNodeId.has(vKey) || parkingClusterByNodeId.get(vKey) === null) {
        parkingClusterByNodeId.set(vKey, clusterId);
      }
    } else {
      taxiwayEdges.push(edge);
    }
  }

  const runwayInterfaceNodes: GraphNodeFeature[] = [];
  const parkingEndpointNodes: ParkingEndpointNode[] = [];
  const intermediateNodes: GraphNodeFeature[] = [];

  for (const node of state.nodes.features) {
    if (node.properties.node_type === 'runway_interface') {
      runwayInterfaceNodes.push(node);
      continue;
    }
    const nodeKey = String(node.properties.id);
    if (node.properties.degree === 1 && parkingClusterByNodeId.has(nodeKey)) {
      parkingEndpointNodes.push({
        feature: node,
        clusterId: parkingClusterByNodeId.get(nodeKey) ?? null,
      });
      continue;
    }
    intermediateNodes.push(node);
  }

  return {
    taxiwayEdges,
    runwayEdges,
    parkingEdges,
    runwayInterfaceNodes,
    parkingEndpointNodes,
    intermediateNodes,
  };
}

export function resolveIntermediateNodeColor(color: unknown): string {
  return String(color || INTERMEDIATE_NODE_COLOR);
}

export interface StandLabelPoint {
  ref: string;
  lat: number;
  lng: number;
  angleDeg: number;
  placement: 'tip-right' | 'tip-left' | 'center';
}

function polylineMidpoint(coords: Array<[number, number]>): {
  lng: number;
  lat: number;
  length: number;
  dx: number;
  dy: number;
} {
  if (coords.length === 1) return { lng: coords[0][0], lat: coords[0][1], length: 0, dx: 1, dy: 0 };
  let total = 0;
  const segLengths: number[] = [];
  for (let i = 1; i < coords.length; i += 1) {
    const len = Math.hypot(coords[i][0] - coords[i - 1][0], coords[i][1] - coords[i - 1][1]);
    segLengths.push(len);
    total += len;
  }
  const first = coords[0];
  const last = coords[coords.length - 1];
  const dx = last[0] - first[0];
  const dy = last[1] - first[1];
  if (total === 0) return { lng: first[0], lat: first[1], length: 0, dx: 1, dy: 0 };
  let remaining = total / 2;
  for (let i = 0; i < segLengths.length; i += 1) {
    const len = segLengths[i];
    if (remaining <= len && len > 0) {
      const t = remaining / len;
      return {
        lng: coords[i][0] + (coords[i + 1][0] - coords[i][0]) * t,
        lat: coords[i][1] + (coords[i + 1][1] - coords[i][1]) * t,
        length: total,
        dx,
        dy,
      };
    }
    remaining -= len;
  }
  return { lng: last[0], lat: last[1], length: total, dx, dy };
}

function resolveScreenAngle(
  dLng: number,
  dLat: number,
  lat: number,
): { angleDeg: number; flipped: boolean } {
  const vx = dLng * Math.cos((lat * Math.PI) / 180);
  const vy = -dLat;
  if (Math.hypot(vx, vy) < 1e-12) return { angleDeg: 0, flipped: false };
  const rawDeg = (Math.atan2(vy, vx) * 180) / Math.PI;
  if (rawDeg > 90) return { angleDeg: rawDeg - 180, flipped: true };
  if (rawDeg < -90) return { angleDeg: rawDeg + 180, flipped: true };
  return { angleDeg: rawDeg, flipped: false };
}

export function collectStandLabels(
  parkingEdges: GraphEdgeFeature[],
  nodes: GraphNodeFeature[],
): StandLabelPoint[] {
  const tipNodeCoords = new Map<string, [number, number]>();
  for (const node of nodes) {
    if (node.properties.degree === 1) {
      tipNodeCoords.set(String(node.properties.id), node.geometry.coordinates);
    }
  }

  interface StandAccumulator {
    tipLng: number;
    tipLat: number;
    tipDx: number;
    tipDy: number;
    tipCount: number;
    midLng: number;
    midLat: number;
    midDx: number;
    midDy: number;
    midWeight: number;
  }

  const accumulators = new Map<string, StandAccumulator>();
  for (const edge of parkingEdges) {
    const rawRef = edge.properties.ref;
    if (typeof rawRef !== 'string') continue;
    const ref = rawRef.trim();
    if (!ref) continue;
    const coords = edge.geometry.coordinates;
    if (!coords.length) continue;

    let entry = accumulators.get(ref);
    if (!entry) {
      entry = {
        tipLng: 0,
        tipLat: 0,
        tipDx: 0,
        tipDy: 0,
        tipCount: 0,
        midLng: 0,
        midLat: 0,
        midDx: 0,
        midDy: 0,
        midWeight: 0,
      };
      accumulators.set(ref, entry);
    }

    const mid = polylineMidpoint(coords);
    const weight = mid.length > 0 ? mid.length : 1;
    entry.midLng += mid.lng * weight;
    entry.midLat += mid.lat * weight;
    const dirLen = Math.hypot(mid.dx, mid.dy);
    if (dirLen > 0) {
      let ux = mid.dx / dirLen;
      let uy = mid.dy / dirLen;
      if (entry.midWeight > 0 && entry.midDx * ux + entry.midDy * uy < 0) {
        ux = -ux;
        uy = -uy;
      }
      entry.midDx += ux * weight;
      entry.midDy += uy * weight;
    }
    entry.midWeight += weight;

    const uTip = tipNodeCoords.get(String(edge.properties.u));
    const vTip = tipNodeCoords.get(String(edge.properties.v));
    const tipCoord = uTip && !vTip ? uTip : vTip && !uTip ? vTip : null;
    if (tipCoord && coords.length >= 2) {
      const start = coords[0];
      const end = coords[coords.length - 1];
      const distStart = Math.hypot(start[0] - tipCoord[0], start[1] - tipCoord[1]);
      const distEnd = Math.hypot(end[0] - tipCoord[0], end[1] - tipCoord[1]);
      const tipPt = distStart <= distEnd ? start : end;
      const prevPt = distStart <= distEnd ? coords[1] : coords[coords.length - 2];
      const vx = tipPt[0] - prevPt[0];
      const vy = tipPt[1] - prevPt[1];
      const vLen = Math.hypot(vx, vy);
      entry.tipLng += tipPt[0];
      entry.tipLat += tipPt[1];
      if (vLen > 0) {
        entry.tipDx += vx / vLen;
        entry.tipDy += vy / vLen;
      }
      entry.tipCount += 1;
    }
  }

  const results: StandLabelPoint[] = [];
  for (const [ref, acc] of accumulators.entries()) {
    if (acc.tipCount > 0) {
      const lng = acc.tipLng / acc.tipCount;
      const lat = acc.tipLat / acc.tipCount;
      const { angleDeg, flipped } = resolveScreenAngle(acc.tipDx, acc.tipDy, lat);
      results.push({
        ref,
        lng,
        lat,
        angleDeg,
        placement: flipped ? 'tip-left' : 'tip-right',
      });
    } else if (acc.midWeight > 0) {
      const lng = acc.midLng / acc.midWeight;
      const lat = acc.midLat / acc.midWeight;
      const { angleDeg } = resolveScreenAngle(acc.midDx, acc.midDy, lat);
      results.push({
        ref,
        lng,
        lat,
        angleDeg,
        placement: 'center',
      });
    }
  }
  return results;
}

export interface RunwayThresholdLabelPoint {
  label: string;
  runwayRef: string;
  lng: number;
  lat: number;
  outwardX: number;
  outwardY: number;
}

function parseRunwayDesignatorHeading(code: string): number | null {
  const match = /^(\d{1,2})/.exec(code);
  if (!match) return null;
  const num = Number(match[1]);
  if (!Number.isFinite(num) || num < 1 || num > 36) return null;
  return (num % 36) * 10;
}

function angularDiffDeg(a: number, b: number): number {
  const diff = Math.abs(a - b) % 360;
  return diff > 180 ? 360 - diff : diff;
}

function planarDistanceSq(a: [number, number], b: [number, number], cosLat: number): number {
  const dx = (b[0] - a[0]) * cosLat;
  const dy = b[1] - a[1];
  return dx * dx + dy * dy;
}

export function collectRunwayThresholdLabels(
  runwayEdges: GraphEdgeFeature[],
): RunwayThresholdLabelPoint[] {
  const groups = new Map<string, Array<[number, number]>>();
  for (const edge of runwayEdges) {
    const rawRef = edge.properties.ref;
    if (typeof rawRef !== 'string') continue;
    const ref = rawRef.trim();
    if (!ref) continue;
    const coords = edge.geometry.coordinates;
    if (!coords.length) continue;
    let pts = groups.get(ref);
    if (!pts) {
      pts = [];
      groups.set(ref, pts);
    }
    for (const coord of coords) {
      pts.push(coord);
    }
  }

  const results: RunwayThresholdLabelPoint[] = [];
  for (const [runwayRef, pts] of groups.entries()) {
    if (pts.length < 2) continue;
    const designators = runwayRef
      .split('/')
      .map(part => part.trim().toUpperCase())
      .filter(Boolean);
    if (!designators.length) continue;

    let meanLat = 0;
    for (const pt of pts) meanLat += pt[1];
    meanLat /= pts.length;
    const cosLat = Math.cos((meanLat * Math.PI) / 180);

    let endA = pts[0];
    let maxDistA = -1;
    for (const pt of pts) {
      const d = planarDistanceSq(pts[0], pt, cosLat);
      if (d > maxDistA) {
        maxDistA = d;
        endA = pt;
      }
    }
    let endB = endA;
    let maxDistB = -1;
    for (const pt of pts) {
      const d = planarDistanceSq(endA, pt, cosLat);
      if (d > maxDistB) {
        maxDistB = d;
        endB = pt;
      }
    }
    if (maxDistB <= 1e-12) continue;

    const vx = (endB[0] - endA[0]) * cosLat;
    const vy = endB[1] - endA[1];
    const norm = Math.hypot(vx, vy);
    if (norm <= 1e-12) continue;

    // Bearing clockwise from North (0 = N, 90 = E, 180 = S, 270 = W)
    const bearingAB = ((Math.atan2(vx, vy) * 180) / Math.PI + 360) % 360;
    const bearingBA = (bearingAB + 180) % 360;

    // Screen-space outward unit vectors (screen X = east, screen Y = south)
    const outAx = -vx / norm;
    const outAy = vy / norm;
    const outBx = vx / norm;
    const outBy = -vy / norm;

    if (designators.length >= 2) {
      const [d1, d2] = designators;
      const h1 = parseRunwayDesignatorHeading(d1);
      const h2 = parseRunwayDesignatorHeading(d2);
      let d1AtA = true;
      if (h1 !== null && h2 !== null) {
        const costDirect = angularDiffDeg(h1, bearingAB) + angularDiffDeg(h2, bearingBA);
        const costSwapped = angularDiffDeg(h1, bearingBA) + angularDiffDeg(h2, bearingAB);
        d1AtA = costDirect <= costSwapped;
      } else if (h1 !== null) {
        d1AtA = angularDiffDeg(h1, bearingAB) <= angularDiffDeg(h1, bearingBA);
      } else if (h2 !== null) {
        d1AtA = angularDiffDeg(h2, bearingBA) <= angularDiffDeg(h2, bearingAB);
      }
      results.push(
        {
          label: d1AtA ? d1 : d2,
          runwayRef,
          lng: endA[0],
          lat: endA[1],
          outwardX: outAx,
          outwardY: outAy,
        },
        {
          label: d1AtA ? d2 : d1,
          runwayRef,
          lng: endB[0],
          lat: endB[1],
          outwardX: outBx,
          outwardY: outBy,
        },
      );
    } else {
      const [d1] = designators;
      const h1 = parseRunwayDesignatorHeading(d1);
      const atA = h1 === null || angularDiffDeg(h1, bearingAB) <= angularDiffDeg(h1, bearingBA);
      results.push({
        label: d1,
        runwayRef,
        lng: atA ? endA[0] : endB[0],
        lat: atA ? endA[1] : endB[1],
        outwardX: atA ? outAx : outBx,
        outwardY: atA ? outAy : outBy,
      });
    }
  }
  return results;
}
