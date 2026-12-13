import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import { extractFlightObservationCoords, flattenPathCoordinates } from '@/domain/edgeGeometryIndex';
import { filletPolyline, segmentScreenAngleDegrees } from '@/domain/geometry';
import type { RgbaColor } from '@/domain/palette';
import {
  FLIGHT_COLORS as flightColors,
  ROUTE_COLORS as routeColors,
  ROUTE_STATUS_LABELS as routeStatusLabels,
  hexToRgba,
} from '@/domain/palette';
import type { RouteComparisonTrajectory } from '@/api/types';
import { escapeHtml } from './mapFormatting';
import {
  applySpreadOffset, buildEdgeOccupants, BULK_TRAFFIC_THRESHOLD, FLOW_CORRIDOR_THRESHOLD,
  buildFlowCorridorEdges,
  computeMaxEdgeOccupancy,
  mergeCorridorChains,
  type PathCollectionLike,
} from './pathOverlay';

export interface TrafficPickBase {
  kind: 'flight' | 'route';
  key: string;
  tooltip: string;
  hoverId: string;
  comparison?: boolean;
}

export interface DeckPathDatum extends TrafficPickBase {
  path: Array<[number, number]>;
  color: RgbaColor;
  haloAlpha: number;
  width: number;
  haloWidth: number;
  dash: [number, number] | null;
}

export interface DeckOriginDatum extends TrafficPickBase {
  position: [number, number];
  color: RgbaColor;
  label: string;
}

export interface DeckObservationDotDatum extends TrafficPickBase {
  position: [number, number];
  color: RgbaColor;
  radius: number;
}

export interface ComparisonPathDatum extends TrafficPickBase {
  dash: [number, number];
  width: number;
  path: Array<[number, number]>;
  color: RgbaColor;
}

export interface ComparisonPointDatum extends TrafficPickBase {
  position: [number, number];
  color: RgbaColor;
  label?: string;
}

export interface DeckArrowDatum {
  position: [number, number];
  angle: number;
  color: RgbaColor;
}

export interface TrafficTargetRef {
  kind: 'route' | 'flight';
  key: string;
}

function approxMeters(a: [number, number], b: [number, number]): number {
  const meanLatRad = ((a[1] + b[1]) / 2) * (Math.PI / 180);
  const dx = (b[0] - a[0]) * 111_320 * Math.max(0.1, Math.cos(meanLatRad));
  const dy = (b[1] - a[1]) * 111_320;
  return Math.hypot(dx, dy);
}

function buildSpacedArrows(
  paths: ReadonlyArray<{ path: Array<[number, number]>; color: RgbaColor }>,
  minSpacingMeters = 120,
): DeckArrowDatum[] {
  const arrows: DeckArrowDatum[] = [];
  for (const { path, color } of paths) {
    if (path.length < 2) continue;
    let accum = minSpacingMeters * 0.55;
    for (let i = 0; i < path.length - 1; i += 1) {
      const prev = path[i];
      const next = path[i + 1];
      const segLen = approxMeters(prev, next);
      if (segLen < 8) {
        accum += segLen;
        continue;
      }
      accum += segLen;
      if (accum < minSpacingMeters) continue;
      accum = 0;
      arrows.push({
        position: [(prev[0] + next[0]) / 2, (prev[1] + next[1]) / 2],
        angle: -segmentScreenAngleDegrees(prev, next) || 0,
        color: [color[0], color[1], color[2], 245],
      });
    }
  }
  return arrows;
}

function lerpRgb(
  a: readonly [number, number, number],
  b: readonly [number, number, number],
  t: number,
): [number, number, number] {
  const k = Math.max(0, Math.min(1, t));
  return [
    Math.round(a[0] + (b[0] - a[0]) * k),
    Math.round(a[1] + (b[1] - a[1]) * k),
    Math.round(a[2] + (b[2] - a[2]) * k),
  ];
}

export const HEATMAP_STOPS: ReadonlyArray<{ t: number; rgb: readonly [number, number, number] }> = [
  { t: 0.0, rgb: [148, 173, 200] }, // cool slate-blue (low frequency)
  { t: 0.35, rgb: [20, 122, 110] }, // teal (moderate flow)
  { t: 0.7, rgb: [217, 119, 6] },   // amber (busy trunk)
  { t: 1.0, rgb: [200, 50, 40] },   // crimson-orange (hottest corridor)
];

export function sampleHeatmapRgb(t: number): [number, number, number] {
  const clamped = Math.max(0, Math.min(1, t));
  for (let i = 0; i < HEATMAP_STOPS.length - 1; i += 1) {
    const a = HEATMAP_STOPS[i];
    const b = HEATMAP_STOPS[i + 1];
    if (clamped <= b.t) {
      const localT = b.t > a.t ? (clamped - a.t) / (b.t - a.t) : 0;
      return lerpRgb(a.rgb, b.rgb, localT);
    }
  }
  const last = HEATMAP_STOPS[HEATMAP_STOPS.length - 1].rgb;
  return [last[0], last[1], last[2]];
}

export function corridorFrequencyRatio(count: number, maxCount: number): number {
  const logMax = Math.log1p(Math.max(1, maxCount));
  if (logMax <= 0) return 1;
  return Math.max(0, Math.min(1, Math.log1p(Math.max(0, count)) / logMax));
}

export function sampleCorridorColor(count: number, maxCount: number): [number, number, number] {
  return sampleHeatmapRgb(corridorFrequencyRatio(count, maxCount));
}

function buildCorridorPathData(
  kind: 'route' | 'flight',
  items: Array<{ id: string; path: PathCollectionLike }>,
  unitLabel: string,
): { corridorData: DeckPathDatum[]; corridorArrows: DeckArrowDatum[]; maxCount: number } {
  const { edges, maxCount } = buildFlowCorridorEdges(items);
  const chains = mergeCorridorChains(edges);
  const corridorData: DeckPathDatum[] = [];

  for (const chain of chains) {
    const ratio = corridorFrequencyRatio(chain.count, maxCount);
    const width = 1.6 + ratio * 1.9;
    const rgb = sampleHeatmapRgb(ratio);
    const alpha = Math.round(165 + ratio * 85);
    const smoothPath = filletPolyline(chain.coordinates, 10, 4);
    corridorData.push({
      kind,
      key: chain.primaryKey,
      hoverId: `${kind}:${chain.primaryKey}`,
      tooltip: `<strong>${chain.count} 条${unitLabel}</strong>经过此滑行段`,
      path: smoothPath,
      color: [rgb[0], rgb[1], rgb[2], alpha],
      haloAlpha: 0,
      width,
      haloWidth: 0,
      dash: null,
    });
  }

  return {
    corridorData,
    corridorArrows: [],
    maxCount,
  };
}

const DENSE_EDGE_THRESHOLD = 4;

function pathMode(items: Array<{ id: string; slot: number; path: PathCollectionLike }>, spread: boolean, bulk: boolean) {
  const corridor = spread && items.length >= FLOW_CORRIDOR_THRESHOLD;
  const occupants = spread && !corridor && !bulk
    ? buildEdgeOccupants(items.sort((a, b) => a.slot - b.slot))
    : new Map<string, string[]>();
  return { corridor, occupants };
}

export function routePresentation(routes: Map<string, MapRouteEntry>, spread: boolean, zoom: number) {
  const items = [...routes].filter(([, entry]) => entry.visible)
    .map(([id, entry]) => ({ id, slot: entry.slot, path: entry.geometry.path }));
  const isBulkRoutes = items.length > BULK_TRAFFIC_THRESHOLD;
  const { corridor, occupants } = pathMode(items, spread, isBulkRoutes);
  return { isBulkRoutes, useRouteCorridor: corridor,
    ...buildRouteTrafficData(routes, isBulkRoutes, spread, corridor, occupants, zoom) };
}

export function flightPresentation(flights: Map<string, MapFlightEntry>, spread: boolean, zoom: number) {
  const visible = [...flights].filter(([, entry]) => entry.trajectoryVisible || entry.pathVisible);
  const items = visible.flatMap(([id, entry]) => entry.pathVisible && entry.geometry.path
    ? [{ id, slot: entry.slot, path: entry.geometry.path }] : []);
  const isBulkFlights = visible.length > BULK_TRAFFIC_THRESHOLD;
  const { corridor, occupants } = pathMode(items, spread, isBulkFlights);
  return { isBulkFlights, useFlightCorridor: corridor,
    ...buildFlightTrafficData(flights, isBulkFlights, spread, corridor, occupants, zoom) };
}

function buildRouteTrafficData(
  routes: Map<string, MapRouteEntry>,
  isBulkRoutes: boolean,
  spreadRoutes: boolean,
  useCorridor: boolean,
  routeEdgeOccupants: Map<string, string[]>,
  spreadZoom: number,
) {
  const routeSolidData: DeckPathDatum[] = [];
  const routeDashedData: DeckPathDatum[] = [];
  const routeAllData: DeckPathDatum[] = [];
  const routeByKey = new Map<string, DeckPathDatum[]>();
  const corridorInputs: Array<{ id: string; path: PathCollectionLike }> = [];

  for (const [routeId, entry] of routes.entries()) {
    if (!entry.visible) continue;
    const route = entry.geometry.route;
    const rejected = route.status === 'rejected';
    const verified = route.status === 'verified' || route.status === 'manual';
    const hex = routeColors[entry.slot % routeColors.length];
    const dense =
      !useCorridor &&
      !isBulkRoutes &&
      spreadRoutes &&
      computeMaxEdgeOccupancy(entry.geometry.path, routeEdgeOccupants) >= DENSE_EDGE_THRESHOLD;
    const alpha = rejected ? (isBulkRoutes ? 135 : 165) : isBulkRoutes ? 200 : 242;
    const haloAlpha = rejected ? 120 : isBulkRoutes ? 200 : 225;
    const color = hexToRgba(hex, alpha);
    const width = isBulkRoutes
      ? verified
        ? 3.4
        : rejected
          ? 2.2
          : 2.8
      : dense
        ? rejected
          ? 2.6
          : 3.2
        : verified
          ? 5.0
          : rejected
            ? 3.4
            : 4.2;
    const haloWidth = width + (isBulkRoutes ? 2.6 : 3.2);
    const tooltip = `<strong>${escapeHtml(entry.label)}</strong><br>${Math.round(route.total_length_m)} m，${route.edge_count} 条边<br>${route.flight_count ?? 0} 架次<br>${escapeHtml(routeStatusLabels[route.status] ?? route.status)}`;

    if (useCorridor) {
      corridorInputs.push({ id: routeId, path: entry.geometry.path });
    }

    const displayPath =
      !useCorridor && !isBulkRoutes && spreadRoutes
        ? applySpreadOffset(entry.geometry.path, routeId, routeEdgeOccupants, true, spreadZoom)
        : entry.geometry.path;
    const polylines = flattenPathCoordinates(displayPath).map(path =>
      isBulkRoutes ? path : filletPolyline(path, 10, 4),
    );
    const bucket: DeckPathDatum[] = [];
    for (const path of polylines) {
      const datum: DeckPathDatum = {
        kind: 'route',
        key: routeId,
        hoverId: `route:${routeId}`,
        tooltip,
        path,
        color,
        haloAlpha,
        width,
        haloWidth,
        dash: rejected ? [8, 6] : null,
      };
      if (!useCorridor) {
        routeAllData.push(datum);
        if (rejected) routeDashedData.push(datum);
        else routeSolidData.push(datum);
      }
      bucket.push(datum);
    }
    if (bucket.length > 0) routeByKey.set(routeId, bucket);
  }

  if (useCorridor) {
    const { corridorData, corridorArrows, maxCount } = buildCorridorPathData('route', corridorInputs, '路径');
    return {
      routeSolidData: corridorData,
      routeDashedData: [] as DeckPathDatum[],
      routeAllData: corridorData,
      routeByKey,
      routeArrows: corridorArrows,
      corridorMaxCount: maxCount,
    };
  }

  return {
    routeSolidData,
    routeDashedData,
    routeAllData,
    routeByKey,
    routeArrows: isBulkRoutes ? [] : buildSpacedArrows(routeAllData, 140),
    corridorMaxCount: 0,
  };
}

function buildFlightTrafficData(
  flights: Map<string, MapFlightEntry>,
  isBulkFlights: boolean,
  spreadRoutes: boolean,
  useCorridor: boolean,
  flightEdgeOccupants: Map<string, string[]>,
  spreadZoom: number,
) {
  const flightPathData: DeckPathDatum[] = [];
  const flightTrajData: DeckPathDatum[] = [];
  const flightDotData: DeckObservationDotDatum[] = [];
  const flightOriginData: DeckOriginDatum[] = [];
  const flightByKey = new Map<string, DeckPathDatum[]>();
  const corridorInputs: Array<{ id: string; path: PathCollectionLike }> = [];

  for (const [key, entry] of flights.entries()) {
    const hex = flightColors[entry.slot % flightColors.length];
    const tooltip = escapeHtml(entry.label);
    const hoverId = `flight:${key}`;
    const bucket: DeckPathDatum[] = [];

    if (entry.pathVisible && entry.geometry.path) {
      if (useCorridor) {
        corridorInputs.push({ id: key, path: entry.geometry.path });
      }
      const dense =
        !useCorridor &&
        !isBulkFlights &&
        spreadRoutes &&
        computeMaxEdgeOccupancy(entry.geometry.path, flightEdgeOccupants) >= DENSE_EDGE_THRESHOLD;
      const displayPath =
        !useCorridor && !isBulkFlights && spreadRoutes
          ? applySpreadOffset(entry.geometry.path, key, flightEdgeOccupants, true, spreadZoom)
          : entry.geometry.path;
      const width = isBulkFlights ? 3.2 : dense ? 3.5 : 4.6;
      const haloWidth = width + (isBulkFlights ? 2.6 : 3.2);
      const color = hexToRgba(hex, isBulkFlights ? 205 : 242);
      for (const rawPath of flattenPathCoordinates(displayPath)) {
        const path = isBulkFlights ? rawPath : filletPolyline(rawPath, 10, 4);
        const datum: DeckPathDatum = {
          kind: 'flight',
          key,
          hoverId,
          tooltip,
          path,
          color,
          haloAlpha: isBulkFlights ? 200 : 230,
          width,
          haloWidth,
          dash: null,
        };
        if (!useCorridor) {
          flightPathData.push(datum);
        }
        bucket.push(datum);
      }
    }

    if (entry.trajectoryVisible) {
      const trajColor = hexToRgba(hex, isBulkFlights ? 165 : 230);
      for (const feature of entry.geometry.flight.features) {
        if (feature.geometry.type === 'LineString') {
          const coords = feature.geometry.coordinates as Array<[number, number]>;
          if (coords.length >= 2) {
            const datum: DeckPathDatum = {
              kind: 'flight',
              key,
              hoverId,
              tooltip,
              path: coords,
              color: trajColor,
              haloAlpha: 160,
              width: isBulkFlights ? 2.2 : 3.0,
              haloWidth: isBulkFlights ? 4.4 : 5.4,
              dash: isBulkFlights ? null : [7, 6],
            };
            flightTrajData.push(datum);
            bucket.push(datum);
          }
        }
      }

      if (!isBulkFlights) {
        const obsCoords = extractFlightObservationCoords(entry.geometry.flight);
        const strokeColor = hexToRgba(hex, 255);
        for (let i = 0; i < obsCoords.length; i += 1) {
          flightDotData.push({
            kind: 'flight',
            key,
            hoverId,
            tooltip,
            position: obsCoords[i],
            color: strokeColor,
            radius: 4,
          });
        }

        const point = entry.geometry.flight.features.find(feature => feature.geometry.type === 'Point');
        const originPos =
          point?.geometry.type === 'Point'
            ? (point.geometry.coordinates as [number, number])
            : obsCoords[0] ?? null;
        if (originPos) {
          flightOriginData.push({
            kind: 'flight',
            key,
            hoverId,
            tooltip,
            position: originPos,
            color: hexToRgba(hex, 240),
            label: String(entry.slot + 1),
          });
        }
      }
    }

    if (bucket.length > 0) flightByKey.set(key, bucket);
  }

  if (useCorridor && corridorInputs.length > 0) {
    const { corridorData, corridorArrows, maxCount } = buildCorridorPathData('flight', corridorInputs, '航班路径');
    return {
      flightPathData: corridorData,
      flightTrajData,
      flightDotData,
      flightOriginData,
      flightByKey,
      flightArrows: corridorArrows,
      corridorMaxCount: maxCount,
    };
  }

  return {
    flightPathData,
    flightTrajData,
    flightDotData,
    flightOriginData,
    flightByKey,
    flightArrows: isBulkFlights ? [] : buildSpacedArrows(flightPathData, 140),
    corridorMaxCount: 0,
  };
}

export function buildComparisonTrafficData(comparisonTrajectories: Map<string, RouteComparisonTrajectory>, selected: string | null = null, hovered?: string) {
  const comparisonPaths: ComparisonPathDatum[] = [];
  const comparisonDots: ComparisonPointDatum[] = [];
  const comparisonOrigins: ComparisonPointDatum[] = [];

  for (const entry of comparisonTrajectories.values()) {
    const pick: TrafficPickBase = { kind: 'flight', key: entry.flightKey, comparison: true,
      hoverId: `comparison-${entry.flightKey}`, tooltip: escapeHtml(entry.label) };
    const hex = flightColors[entry.slot % flightColors.length];
    const lineColor = hexToRgba(hex, 200);
    const dotColor = hexToRgba(hex, 242);
    for (const feature of entry.geometry.flight.features) {
      if (feature.geometry.type === 'LineString') {
        const coords = feature.geometry.coordinates as Array<[number, number]>;
        if (coords.length >= 2) comparisonPaths.push({ ...pick, path: coords, color: lineColor, dash: [6, 5], width: selected === entry.flightKey ? 4 : 2.5 });
      }
    }
    const obsCoords = extractFlightObservationCoords(entry.geometry.flight);
    for (const coord of obsCoords) {
      comparisonDots.push({ ...pick, position: coord, color: dotColor });
    }
    const point = entry.geometry.flight.features.find(feature => feature.geometry.type === 'Point');
    const originPos =
      point?.geometry.type === 'Point'
        ? (point.geometry.coordinates as [number, number])
        : obsCoords[0] ?? null;
    if (originPos) {
      comparisonOrigins.push({ ...pick,
        position: originPos,
        color: hexToRgba(hex, 230),
        label: String(entry.slot + 1),
      });
    }
  }

  const active = hovered && comparisonTrajectories.has(hovered) ? hovered : selected;
  const emphasize = <T extends ComparisonPathDatum | ComparisonPointDatum>(items: T[]): T[] => {
    if (!active || !comparisonTrajectories.has(active)) return items;
    return items.map(item => item.key === active ? item
      : { ...item, color: [...item.color.slice(0, 3), 55] as RgbaColor })
      .sort((a, b) => Number(a.key === active) - Number(b.key === active));
  };
  return { comparisonPaths: emphasize(comparisonPaths), comparisonDots: emphasize(comparisonDots),
    comparisonOrigins: emphasize(comparisonOrigins) };
}

export function buildTrafficHighlightData(
  active: TrafficTargetRef | null,
  routeByKey: Map<string, DeckPathDatum[]>,
  flightByKey: Map<string, DeckPathDatum[]>,
  flights: Map<string, MapFlightEntry>,
) {
  if (!active) {
    return {
      highlightData: [] as DeckPathDatum[],
      highlightPoints: [] as Array<{ position: [number, number]; color: RgbaColor }>,
      highlightArrows: [] as DeckArrowDatum[],
    };
  }
  const bucket = active.kind === 'route' ? routeByKey.get(active.key) : flightByKey.get(active.key);
  if (!bucket || bucket.length === 0) {
    return {
      highlightData: [] as DeckPathDatum[],
      highlightPoints: [] as Array<{ position: [number, number]; color: RgbaColor }>,
      highlightArrows: [] as DeckArrowDatum[],
    };
  }
  const highlightData: DeckPathDatum[] = bucket.map(item => ({
    ...item,
    color: [item.color[0], item.color[1], item.color[2], 255] as RgbaColor,
    haloAlpha: 245,
    width: item.width + 1.8,
    haloWidth: item.width + 6,
  }));
  const highlightPoints: Array<{ position: [number, number]; color: RgbaColor }> = [];
  if (active.kind === 'flight') {
    const flightEntry = flights.get(active.key);
    if (flightEntry?.trajectoryVisible) {
      const obsCoords = extractFlightObservationCoords(flightEntry.geometry.flight);
      const hex = flightColors[flightEntry.slot % flightColors.length];
      const stroke = hexToRgba(hex, 255);
      for (const coord of obsCoords) {
        highlightPoints.push({ position: coord, color: stroke });
      }
    }
  }
  return {
    highlightData,
    highlightPoints,
    highlightArrows: buildSpacedArrows(highlightData, 80),
  };
}
