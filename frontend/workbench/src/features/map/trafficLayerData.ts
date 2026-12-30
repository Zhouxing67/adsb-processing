import type { MapFlightEntry, TrafficRouteEntry } from '@/api/types';
import { extractFlightObservationCoords } from '@/domain/edgeGeometryIndex';
import { segmentScreenAngleDegrees } from '@/domain/geometry';
import type { RgbaColor } from '@/domain/palette';
import {
  FLIGHT_COLORS as flightColors,
  ROUTE_STATUS_LABELS as routeStatusLabels,
  hexToRgba,
} from '@/domain/palette';
import type { RouteComparisonTrajectory } from '@/api/types';
import { buildPathPresentation, directionMarks, type PathInput } from './matchedPath';
import { escapeHtml } from './mapFormatting';
const BULK_TRAFFIC_THRESHOLD = 30;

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
  matched?: boolean;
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

// Only identity, geometry and business metadata cross into the shared path renderer.
export function pathPresentation(
  flights: Map<string, MapFlightEntry>, routes: Map<string, TrafficRouteEntry>, spread: boolean,
) {
  const inputs: PathInput<TrafficPickBase>[] = [];
  let visibleRoutes = 0;
  for (const [key, entry] of routes) {
    if (!entry.visible) continue;
    visibleRoutes++;
    if ('owner' in entry) {
      const hoverId = `route:${key}`;
      inputs.push({ id: hoverId, geometry: entry.geometry.path, movement: entry.movement, color: entry.color,
        foreground: entry.foreground,
        pick: { kind: 'route', key, hoverId, tooltip: escapeHtml(entry.label) } });
      continue;
    }
    const route = entry.geometry.route;
    const tooltip = `<strong>${escapeHtml(entry.label)}</strong><br>${Math.round(route.total_length_m)} m，${route.edge_count} 条边<br>${route.flight_count ?? 0} 架次<br>${escapeHtml(routeStatusLabels[route.status] ?? route.status)}`;
    const hoverId = `route:${key}`;
    inputs.push({ id: hoverId, geometry: entry.geometry.path, movement: route.movement,
      pick: { kind: 'route', key, hoverId, tooltip } });
  }
  for (const [key, entry] of flights) {
    if (!entry.pathVisible || !entry.geometry.path) continue;
    const hoverId = `flight:${key}`;
    inputs.push({ id: hoverId, geometry: entry.geometry.path, movement: key.split(':', 1)[0],
      pick: { kind: 'flight', key, hoverId, tooltip: escapeHtml(entry.label) } });
  }
  return { ...buildPathPresentation(inputs, spread), isBulkRoutes: visibleRoutes > BULK_TRAFFIC_THRESHOLD };
}

export function trajectoryPresentation(flights: Map<string, MapFlightEntry>) {
  const visible = [...flights.values()].filter(entry => entry.trajectoryVisible || entry.pathVisible);
  const isBulkFlights = visible.length > BULK_TRAFFIC_THRESHOLD;
  const flightTrajData: DeckPathDatum[] = [];
  const flightDotData: DeckObservationDotDatum[] = [];
  const flightOriginData: DeckOriginDatum[] = [];
  const flightByKey = new Map<string, DeckPathDatum[]>();

  for (const [key, entry] of flights.entries()) {
    const hex = flightColors[entry.slot % flightColors.length];
    const tooltip = escapeHtml(entry.label);
    const hoverId = `flight:${key}`;
    const bucket: DeckPathDatum[] = [];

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

  return { isBulkFlights, flightTrajData, flightDotData, flightOriginData, flightByKey };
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
  pathsById: ReadonlyMap<string, readonly DeckPathDatum[]>,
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
  const paths = pathsById.get(`${active.kind}:${active.key}`) ?? [];
  const raw = active.kind === 'flight' ? flightByKey.get(active.key) : undefined;
  const bucket = raw ? [...paths, ...raw] : paths;
  if (!bucket.length) {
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
    highlightArrows: highlightData.flatMap(item => item.matched ? directionMarks(item) : buildSpacedArrows([item], 80)),
  };
}
