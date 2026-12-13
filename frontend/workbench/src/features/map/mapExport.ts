import type {
  MapFlightEntry,
  MapRouteEntry,
  RouteComparisonTrajectory,
  SourceEdgeFeatureCollection,
  WorkbenchState,
} from '../../api/types';
import { MAP_OVERLAY_COLORS, RUNWAY_INTERFACE_COLOR, type RgbaColor } from '../../domain/palette';
import {
  collectStandLabels,
  partitionAirportGraph,
  resolveEdgeColor,
  resolveEdgeWeight,
  resolveIntermediateNodeColor,
  resolveParkingColor,
} from './graphLayers';
import { escapeHtml } from './mapFormatting';
import type { PathCollectionLike } from './pathOverlay';
import { sourceEdgeStyle } from './sourceEdgeLayer';
import {
  buildComparisonTrafficData,
  corridorFrequencyRatio,
  flightPresentation,
  HEATMAP_STOPS,
  routePresentation,
  sampleCorridorColor,
  type ComparisonPathDatum,
  type ComparisonPointDatum,
  type DeckArrowDatum,
  type DeckPathDatum,
} from './trafficLayerData';
import type { MapPreviewLine } from './types';

export interface AirportMapExportVisibility {
  taxiways: boolean;
  runways: boolean;
  runwayInterfaces: boolean;
  parking: boolean;
  standLabels?: boolean;
  intermediateNodes: boolean;
  sourceEdges: boolean;
}

export interface AirportMapExportInput {
  state: WorkbenchState;
  flights: Map<string, MapFlightEntry>;
  routes: Map<string, MapRouteEntry>;
  selectedComparisonKey?: string | null;
  comparisonTrajectories: Map<string, RouteComparisonTrajectory>;
  sourceEdges: SourceEdgeFeatureCollection | null;
  selectedSourceEdgeId?: string | null;
  highlightOverlays?: ReadonlyArray<MapPreviewLine>;
  visibility: AirportMapExportVisibility;
  colorByCluster: boolean;
  spreadRoutes: boolean;
  includeAnnotations?: boolean;
}

export interface AirportMapSvgResult {
  svg: string;
  width: number;
  height: number;
}

export interface AirportMapExportResult {
  filename: string;
  width: number;
  height: number;
}

export type MapExportFormat = 'png' | 'svg';

const LOGICAL_LONG_SIDE = 2400;
const CANVAS_PADDING = 80;
const STROKE_SCALE = 1.15;
const MAX_PNG_DIMENSION = 8192;
const EARTH_EQUATOR_CIRCUMFERENCE_M = 2 * Math.PI * 6_378_137;

const UI_FONT_FAMILY = "'Segoe UI', 'Microsoft YaHei', Arial, Helvetica, sans-serif";
const MONO_FONT_FAMILY = "'Cascadia Mono', 'JetBrains Mono', Consolas, 'Courier New', monospace";

const EDGE_OPACITY_OVERLAY = 87 / 255;
const EDGE_OPACITY_BASE = 209 / 255;
const PARKING_DOT_OPACITY_OVERLAY = 115 / 255;
const PARKING_DOT_OPACITY_BASE = 230 / 255;
const INTERMEDIATE_NODE_OPACITY = 217 / 255;

const STAND_LABEL_STYLE = {
  minSize: 6,
  maxSize: 13.5,
  baseSize: 6,
  referenceZoom: 13,
  zoomBias: 1,
  zoomStep: 1.25,
  tipGap: 7,
  paddingX: 2.5,
  paddingY: 1.5,
  text: '#334155',
} as const;

interface MercatorPoint {
  x: number;
  y: number;
}

function projectMercator(lng: number, lat: number): MercatorPoint {
  const clampedLat = Math.max(-85.05112878, Math.min(85.05112878, lat));
  const sinLat = Math.sin((clampedLat * Math.PI) / 180);
  return {
    x: (lng + 180) / 360,
    y: 0.5 - Math.log((1 + sinLat) / (1 - sinLat)) / (4 * Math.PI),
  };
}

function fmt(value: number): string {
  return Number.isFinite(value) ? value.toFixed(2) : '0';
}

function polylinePointsAttr(
  coordinates: ReadonlyArray<[number, number]>,
  toSvg: (lng: number, lat: number) => MercatorPoint,
): string {
  return coordinates
    .map(([lng, lat]) => {
      const pt = toSvg(lng, lat);
      return `${fmt(pt.x)},${fmt(pt.y)}`;
    })
    .join(' ');
}

function collectGeoJsonCoords(
  collection: PathCollectionLike | null | undefined,
  visit: (lng: number, lat: number) => void,
): void {
  if (!collection) return;
  for (const feature of collection.features) {
    if (feature.geometry.type === 'Point') {
      const [lng, lat] = feature.geometry.coordinates as [number, number];
      visit(lng, lat);
    } else if (feature.geometry.type === 'LineString') {
      for (const [lng, lat] of feature.geometry.coordinates as Array<[number, number]>) {
        visit(lng, lat);
      }
    } else if (feature.geometry.type === 'MultiLineString') {
      for (const line of feature.geometry.coordinates as Array<Array<[number, number]>>) {
        for (const [lng, lat] of line) visit(lng, lat);
      }
    }
  }
}

function rgb([r, g, b]: readonly [number, number, number] | RgbaColor): string {
  return '#' + [r, g, b].map(channel => channel.toString(16).padStart(2, '0')).join('');
}

function formatScaledDash(dash: readonly [number, number], strokeWidth: number): string {
  const dashLen = Math.max(dash[0] * STROKE_SCALE, strokeWidth * 1.4);
  const gapLen = Math.max(dash[1] * STROKE_SCALE, strokeWidth * 1.45);
  return `${fmt(dashLen)} ${fmt(gapLen)}`;
}

function renderFlightBadgeSvg(
  pt: MercatorPoint,
  label: string,
  color: string,
  radius: number,
  opacity = 1,
): string {
  const scaledRadius = radius * STROKE_SCALE;
  return (
    `<g transform="translate(${fmt(pt.x)} ${fmt(pt.y)})" opacity="${fmt(opacity)}">` +
    `<circle r="${fmt(scaledRadius)}" fill="${escapeHtml(color)}" stroke="#ffffff" stroke-width="${fmt(1.8 * STROKE_SCALE)}"/>` +
    `<text x="0" y="0.5" text-anchor="middle" dominant-baseline="central" fill="#ffffff" font-family="${UI_FONT_FAMILY}" font-size="${fmt(scaledRadius * 1.05)}" font-weight="700">${escapeHtml(label)}</text>` +
    `</g>`
  );
}

function pickNiceScaleMeters(targetMeters: number, maxMeters: number): number {
  if (!Number.isFinite(targetMeters) || targetMeters <= 0 || !Number.isFinite(maxMeters) || maxMeters <= 0) {
    return 0;
  }
  const mantissas = [1, 2, 2.5, 5];
  const baseExp = Math.floor(Math.log10(targetMeters));
  let best = 0;
  let bestLogDist = Number.POSITIVE_INFINITY;
  for (let exp = baseExp - 2; exp <= baseExp + 2; exp += 1) {
    const pow = Math.pow(10, exp);
    for (const m of mantissas) {
      const candidate = m * pow;
      if (candidate <= 0 || candidate > maxMeters * (1 + 1e-9)) continue;
      const logDist = Math.abs(Math.log10(candidate) - Math.log10(targetMeters));
      if (logDist < bestLogDist) {
        best = candidate;
        bestLogDist = logDist;
      }
    }
  }
  return best;
}

function formatCompactNumber(value: number): string {
  const rounded = Math.round(value * 1000) / 1000;
  return Number.isInteger(rounded) ? String(rounded) : String(rounded);
}

function formatScaleLabel(meters: number): string {
  if (meters >= 1000) return `${formatCompactNumber(meters / 1000)} km`;
  if (meters >= 1) return `${formatCompactNumber(meters)} m`;
  return `${formatCompactNumber(meters * 100)} cm`;
}

interface CorridorLegendSpec {
  id: string;
  gradientId: string;
  label: string;
  maxCount: number;
}

function buildCorridorGradientStops(maxCount: number): Array<{ offsetPct: number; color: string }> {
  if (maxCount <= 1) {
    const color = rgb(sampleCorridorColor(1, 1));
    return [
      { offsetPct: 0, color },
      { offsetPct: 100, color },
    ];
  }
  const rMin = corridorFrequencyRatio(1, maxCount);
  const span = Math.max(1e-9, 1 - rMin);
  const stops: Array<{ offsetPct: number; color: string }> = [
    { offsetPct: 0, color: rgb(sampleCorridorColor(1, maxCount)) },
  ];
  for (const stop of HEATMAP_STOPS) {
    if (stop.t > rMin + 1e-6 && stop.t < 1 - 1e-6) {
      stops.push({ offsetPct: ((stop.t - rMin) / span) * 100, color: rgb(stop.rgb) });
    }
  }
  stops.push({ offsetPct: 100, color: rgb(sampleCorridorColor(maxCount, maxCount)) });
  return stops;
}

function renderAnnotationsSvg(
  width: number,
  baseHeight: number,
  meanLat: number,
  scale: number,
  corridorLegends: ReadonlyArray<CorridorLegendSpec>,
): { defs: string; layer: string; totalHeight: number } {
  const marginX = Math.min(48, Math.max(16, Math.round(width * 0.04)));
  const marginBottom = 28;
  const rowGap = 12;
  const colGap = 18;
  const availW = Math.max(120, width - marginX * 2);

  interface AnnotationBlock {
    w: number;
    h: number;
    render(boxX: number, boxY: number): string;
  }

  const blocks: AnnotationBlock[] = [];
  const defsList: string[] = [];

  // 1. Corridor legends (each uses shared log1p normalization & sampleCorridorColor)
  for (const legend of corridorLegends) {
    if (legend.maxCount <= 0) continue;
    const barW = Math.min(240, Math.max(88, availW - 36));
    const barH = 14;
    const boxW = barW + 36;
    const boxH = 68;
    const stops = buildCorridorGradientStops(legend.maxCount);
    const stopsXml = stops
      .map(s => `<stop offset="${fmt(s.offsetPct)}%" stop-color="${s.color}"/>`)
      .join('');
    defsList.push(
      `<linearGradient id="${escapeHtml(legend.gradientId)}" x1="0%" y1="0%" x2="100%" y2="0%">${stopsXml}</linearGradient>`,
    );

    blocks.push({
      w: boxW,
      h: boxH,
      render(boxX, boxY) {
        const barX = boxX + 18;
        const barY = boxY + 28;
        const ticks: string[] = [];
        if (legend.maxCount <= 1) {
          ticks.push(
            `<text x="${fmt(barX + barW / 2)}" y="${fmt(barY + barH + 17)}" text-anchor="middle" fill="#475569" font-family="${MONO_FONT_FAMILY}" font-size="15" font-weight="500">1</text>`,
          );
        } else {
          ticks.push(
            `<text x="${fmt(barX)}" y="${fmt(barY + barH + 17)}" text-anchor="start" fill="#475569" font-family="${MONO_FONT_FAMILY}" font-size="15" font-weight="500">1</text>`,
          );
          if (legend.maxCount >= 4) {
            const rMin = corridorFrequencyRatio(1, legend.maxCount);
            const midCount = Math.round(Math.expm1(0.5 * (Math.log1p(1) + Math.log1p(legend.maxCount))));
            if (midCount > 1 && midCount < legend.maxCount) {
              const p = (corridorFrequencyRatio(midCount, legend.maxCount) - rMin) / (1 - rMin);
              if (p > 0.22 && p < 0.78) {
                ticks.push(
                  `<text x="${fmt(barX + barW * p)}" y="${fmt(barY + barH + 17)}" text-anchor="middle" fill="#64748b" font-family="${MONO_FONT_FAMILY}" font-size="14" font-weight="500">${midCount}</text>`,
                );
              }
            }
          }
          ticks.push(
            `<text x="${fmt(barX + barW)}" y="${fmt(barY + barH + 17)}" text-anchor="end" fill="#475569" font-family="${MONO_FONT_FAMILY}" font-size="15" font-weight="500">${legend.maxCount}</text>`,
          );
        }
        return (
          `<g id="${escapeHtml(legend.id)}">` +
          `<rect x="${fmt(boxX)}" y="${fmt(boxY)}" width="${fmt(boxW)}" height="${fmt(boxH)}" rx="6" fill="#ffffff" fill-opacity="0.94" stroke="#cbd5e1" stroke-width="1.2"/>` +
          `<text x="${fmt(barX)}" y="${fmt(boxY + 19)}" fill="#334155" font-family="${UI_FONT_FAMILY}" font-size="15" font-weight="600">${escapeHtml(legend.label)}</text>` +
          `<rect x="${fmt(barX)}" y="${fmt(barY)}" width="${fmt(barW)}" height="${fmt(barH)}" rx="3" fill="url(#${escapeHtml(legend.gradientId)})" stroke="#cbd5e1" stroke-width="1"/>` +
          ticks.join('') +
          `</g>`
        );
      },
    });
  }

  // 2. Engineering scale bar computed directly from actual SVG Mercator scale & meanLat
  const metersPerSvgPx =
    (EARTH_EQUATOR_CIRCUMFERENCE_M * Math.max(0.01, Math.cos((meanLat * Math.PI) / 180))) / scale;
  const maxBarPx = Math.max(48, Math.min(340, availW - 32));
  const targetBarPx = Math.min(220, maxBarPx * 0.78);
  const scaleMeters = pickNiceScaleMeters(metersPerSvgPx * targetBarPx, metersPerSvgPx * maxBarPx);
  if (scaleMeters > 0) {
    const barPx = scaleMeters / metersPerSvgPx;
    const boxW = Math.min(availW, Math.max(barPx + 32, 92));
    const boxH = 48;
    const labelText = formatScaleLabel(scaleMeters);
    blocks.push({
      w: boxW,
      h: boxH,
      render(boxX, boxY) {
        const x1 = boxX + (boxW - barPx) / 2;
        const x2 = x1 + barPx;
        const y = boxY + 34;
        const tick = 8;
        return (
          `<g id="annotation-scale-bar" data-scale-meters="${scaleMeters}">` +
          `<rect x="${fmt(boxX)}" y="${fmt(boxY)}" width="${fmt(boxW)}" height="${fmt(boxH)}" rx="6" fill="#ffffff" fill-opacity="0.94" stroke="#cbd5e1" stroke-width="1.2"/>` +
          `<line x1="${fmt(x1)}" y1="${fmt(y)}" x2="${fmt(x2)}" y2="${fmt(y)}" stroke="#334155" stroke-width="2.6" stroke-linecap="square"/>` +
          `<line x1="${fmt(x1)}" y1="${fmt(y - tick)}" x2="${fmt(x1)}" y2="${fmt(y + 1)}" stroke="#334155" stroke-width="2"/>` +
          `<line x1="${fmt(x2)}" y1="${fmt(y - tick)}" x2="${fmt(x2)}" y2="${fmt(y + 1)}" stroke="#334155" stroke-width="2"/>` +
          `<text x="${fmt((x1 + x2) / 2)}" y="${fmt(boxY + 21)}" text-anchor="middle" fill="#334155" font-family="${MONO_FONT_FAMILY}" font-size="18" font-weight="600">${labelText}</text>` +
          `</g>`
        );
      },
    });
  }

  if (blocks.length === 0) {
    return { defs: '', layer: '', totalHeight: baseHeight };
  }

  // Pack blocks into rows from right to left; wrap to vertical stack on narrow canvases
  const rows: AnnotationBlock[][] = [];
  let currentRow: AnnotationBlock[] = [];
  let currentRowW = 0;
  for (const block of blocks) {
    const needed = currentRow.length === 0 ? block.w : colGap + block.w;
    if (currentRow.length > 0 && currentRowW + needed > availW) {
      rows.push(currentRow);
      currentRow = [block];
      currentRowW = block.w;
    } else {
      currentRow.push(block);
      currentRowW += needed;
    }
  }
  if (currentRow.length > 0) rows.push(currentRow);

  const rowHeights = rows.map(row => Math.max(...row.map(b => b.h)));
  const totalBlockH = rowHeights.reduce((sum, h) => sum + h, 0) + rowGap * (rows.length - 1);
  const totalHeight = Math.round(baseHeight + totalBlockH + marginBottom + 16);

  const rendered: string[] = [];
  let rowBottomY = totalHeight - marginBottom;
  for (let r = rows.length - 1; r >= 0; r -= 1) {
    const row = rows[r];
    const rowH = rowHeights[r];
    let rightX = width - marginX;
    for (let i = row.length - 1; i >= 0; i -= 1) {
      const block = row[i];
      const boxX = Math.max(marginX, rightX - block.w);
      const boxY = rowBottomY - block.h;
      rendered.push(block.render(boxX, boxY));
      rightX = boxX - colGap;
    }
    rowBottomY -= rowH + rowGap;
  }

  return {
    defs: defsList.length ? `<defs>${defsList.join('')}</defs>` : '',
    layer: `<g id="layer-annotations">${rendered.join('')}</g>`,
    totalHeight,
  };
}

/** Builds a pure white-background, publication-ready SVG matching the currently visible layers and overlays. */
export function buildAirportMapSvg(input: AirportMapExportInput): AirportMapSvgResult {
  const {
    state,
    flights,
    routes,
    comparisonTrajectories,
    sourceEdges,
    selectedSourceEdgeId = null,
    highlightOverlays = [],
    visibility,
    colorByCluster,
    spreadRoutes,
    includeAnnotations = false,
  } = input;

  const partition = partitionAirportGraph(state);

  let minX = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let minY = Number.POSITIVE_INFINITY;
  let maxY = Number.NEGATIVE_INFINITY;
  let latSum = 0;
  let latCount = 0;

  const includeCoord = (lng: number, lat: number) => {
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;
    const pt = projectMercator(lng, lat);
    if (pt.x < minX) minX = pt.x;
    if (pt.x > maxX) maxX = pt.x;
    if (pt.y < minY) minY = pt.y;
    if (pt.y > maxY) maxY = pt.y;
    latSum += lat;
    latCount += 1;
  };

  const includeEdges = (edges: typeof partition.taxiwayEdges) => {
    for (const edge of edges) {
      for (const [lng, lat] of edge.geometry.coordinates) {
        includeCoord(lng, lat);
      }
    }
  };

  // Compute bounds from actually visible layers first
  if (visibility.taxiways) includeEdges(partition.taxiwayEdges);
  if (visibility.runways) includeEdges(partition.runwayEdges);
  if (visibility.parking) {
    includeEdges(partition.parkingEdges);
    for (const item of partition.parkingEndpointNodes) {
      const [lng, lat] = item.feature.geometry.coordinates;
      includeCoord(lng, lat);
    }
  }
  if (visibility.intermediateNodes) {
    for (const node of partition.intermediateNodes) {
      const [lng, lat] = node.geometry.coordinates;
      includeCoord(lng, lat);
    }
  }
  if (visibility.runwayInterfaces) {
    for (const node of partition.runwayInterfaceNodes) {
      const [lng, lat] = node.geometry.coordinates;
      includeCoord(lng, lat);
    }
  }
  for (const entry of flights.values()) {
    if (entry.trajectoryVisible) collectGeoJsonCoords(entry.geometry.flight, includeCoord);
    if (entry.pathVisible && entry.geometry.path) collectGeoJsonCoords(entry.geometry.path, includeCoord);
  }
  for (const entry of routes.values()) {
    if (entry.visible) collectGeoJsonCoords(entry.geometry.path, includeCoord);
  }
  for (const entry of comparisonTrajectories.values()) {
    collectGeoJsonCoords(entry.geometry.flight, includeCoord);
  }
  if (visibility.sourceEdges && sourceEdges?.features.length) {
    for (const feature of sourceEdges.features) {
      for (const [lng, lat] of feature.geometry.coordinates) {
        includeCoord(lng, lat);
      }
    }
  }
  for (const overlay of highlightOverlays) {
    if (overlay.geometry.type === 'Point') {
      const [lng, lat] = overlay.geometry.coordinates;
      includeCoord(lng, lat);
    } else {
      for (const [lng, lat] of overlay.geometry.coordinates) {
        includeCoord(lng, lat);
      }
    }
  }

  // Fallback to full graph bounds if all individual layers were toggled off
  if (!Number.isFinite(minX) || !Number.isFinite(minY)) {
    for (const edge of state.edges.features) {
      for (const [lng, lat] of edge.geometry.coordinates) includeCoord(lng, lat);
    }
    for (const node of state.nodes.features) {
      const [lng, lat] = node.geometry.coordinates;
      includeCoord(lng, lat);
    }
  }

  if (!Number.isFinite(minX) || !Number.isFinite(minY)) {
    return {
      svg: '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="800" viewBox="0 0 1200 800"><rect width="1200" height="800" fill="#ffffff"/></svg>',
      width: 1200,
      height: 800,
    };
  }

  const spanX = Math.max(maxX - minX, 1e-7);
  const spanY = Math.max(maxY - minY, 1e-7);
  const innerLong = LOGICAL_LONG_SIDE - CANVAS_PADDING * 2;
  const scale = innerLong / Math.max(spanX, spanY);
  const drawWidth = Math.max(200, spanX * scale);
  const drawHeight = Math.max(200, spanY * scale);
  const width = Math.round(drawWidth + CANVAS_PADDING * 2);
  const height = Math.round(drawHeight + CANVAS_PADDING * 2);
  const meanLat = latCount > 0 ? latSum / latCount : 40;

  const toSvg = (lng: number, lat: number): MercatorPoint => {
    const pt = projectMercator(lng, lat);
    return {
      x: CANVAS_PADDING + (pt.x - minX) * scale,
      y: CANVAS_PADDING + (pt.y - minY) * scale,
    };
  };

  const exportZoom = Math.max(12, Math.min(20, Math.log2(scale / 256)));
  const hasVisibleFlight = [...flights.values()].some(
    entry => entry.trajectoryVisible || (entry.pathVisible && Boolean(entry.geometry.path)),
  );
  const hasVisibleRoute = [...routes.values()].some(entry => entry.visible);
  const hasOverlay = hasVisibleFlight || hasVisibleRoute || comparisonTrajectories.size > 0;
  const edgeOpacity = hasOverlay ? EDGE_OPACITY_OVERLAY : EDGE_OPACITY_BASE;

  const layers: string[] = [];

  if (visibility.sourceEdges && sourceEdges?.features.length) {
    const elements: string[] = [];
    for (const feature of sourceEdges.features) {
      const coords = feature.geometry.coordinates;
      if (coords.length < 2) continue;
      const spec = sourceEdgeStyle(feature, selectedSourceEdgeId);
      const strokeWidth = spec.weight * STROKE_SCALE;
      const dash = formatScaledDash(spec.dashArray, strokeWidth);
      elements.push(
        `<polyline fill="none" stroke="${escapeHtml(spec.color)}" stroke-width="${fmt(strokeWidth)}" stroke-opacity="${fmt(spec.opacity)}" stroke-dasharray="${dash}" stroke-linecap="round" stroke-linejoin="round" points="${polylinePointsAttr(coords, toSvg)}"/>`,
      );
    }
    if (elements.length) layers.push(`<g id="layer-source-edges">${elements.join('')}</g>`);
  }

  const renderGraphEdges = (id: string, edges: typeof partition.taxiwayEdges) => {
    if (!edges.length) return;
    const elements: string[] = [];
    for (const edge of edges) {
      const coords = edge.geometry.coordinates;
      if (coords.length < 2) continue;
      const clusterId = typeof edge.properties.cluster_id === 'number' ? edge.properties.cluster_id : null;
      const color = resolveEdgeColor(edge.properties.aeroway, clusterId, colorByCluster);
      const weight = resolveEdgeWeight(edge.properties.aeroway, clusterId, hasOverlay, colorByCluster) * STROKE_SCALE;
      elements.push(
        `<polyline fill="none" stroke="${escapeHtml(color)}" stroke-width="${fmt(weight)}" stroke-opacity="${fmt(edgeOpacity)}" stroke-linecap="round" stroke-linejoin="round" points="${polylinePointsAttr(coords, toSvg)}"/>`,
      );
    }
    if (elements.length) layers.push(`<g id="${id}">${elements.join('')}</g>`);
  };

  if (visibility.taxiways) renderGraphEdges('layer-taxiways', partition.taxiwayEdges);
  if (visibility.runways) renderGraphEdges('layer-runways', partition.runwayEdges);

  if (visibility.parking) {
    renderGraphEdges('layer-parking-edges', partition.parkingEdges);
    if (partition.parkingEndpointNodes.length) {
      const endpointOpacity = hasOverlay ? PARKING_DOT_OPACITY_OVERLAY : PARKING_DOT_OPACITY_BASE;
      const circles = partition.parkingEndpointNodes.map(({ feature, clusterId }) => {
        const [lng, lat] = feature.geometry.coordinates;
        const pt = toSvg(lng, lat);
        const fill = resolveParkingColor(clusterId, colorByCluster);
        return `<circle cx="${fmt(pt.x)}" cy="${fmt(pt.y)}" r="${fmt(3.6 * STROKE_SCALE)}" fill="${escapeHtml(fill)}" fill-opacity="${fmt(endpointOpacity)}" stroke="#ffffff" stroke-width="${fmt(1.2 * STROKE_SCALE)}"/>`;
      });
      layers.push(`<g id="layer-parking-endpoints">${circles.join('')}</g>`);
    }
  }

  if (visibility.intermediateNodes && partition.intermediateNodes.length) {
    const circles = partition.intermediateNodes.map(node => {
      const [lng, lat] = node.geometry.coordinates;
      const pt = toSvg(lng, lat);
      const radius = Math.max(Number(node.properties.radius) || 0, 3.2) * STROKE_SCALE;
      const fill = resolveIntermediateNodeColor(node.properties.color);
      return `<circle cx="${fmt(pt.x)}" cy="${fmt(pt.y)}" r="${fmt(radius)}" fill="${escapeHtml(fill)}" fill-opacity="${fmt(INTERMEDIATE_NODE_OPACITY)}" stroke="#ffffff" stroke-width="${fmt(1.1 * STROKE_SCALE)}"/>`;
    });
    layers.push(`<g id="layer-intermediate-nodes">${circles.join('')}</g>`);
  }

  if (visibility.runwayInterfaces && partition.runwayInterfaceNodes.length) {
    const size = 18 * STROKE_SCALE;
    const half = size / 2;
    const badges = partition.runwayInterfaceNodes.map(node => {
      const [lng, lat] = node.geometry.coordinates;
      const pt = toSvg(lng, lat);
      return (
        `<g transform="translate(${fmt(pt.x)} ${fmt(pt.y)})">` +
        `<rect x="${fmt(-half)}" y="${fmt(-half)}" width="${fmt(size)}" height="${fmt(size)}" rx="${fmt(3.5 * STROKE_SCALE)}" fill="${RUNWAY_INTERFACE_COLOR}" stroke="#ffffff" stroke-width="${fmt(1.5 * STROKE_SCALE)}"/>` +
        `<text x="0" y="0.5" text-anchor="middle" dominant-baseline="central" fill="#ffffff" font-family="${UI_FONT_FAMILY}" font-size="${fmt(11 * STROKE_SCALE)}" font-weight="700">R</text>` +
        `</g>`
      );
    });
    layers.push(`<g id="layer-runway-interfaces">${badges.join('')}</g>`);
  }

  if (visibility.parking && visibility.standLabels) {
    const standLabels = collectStandLabels(partition.parkingEdges, state.nodes.features);
    if (standLabels.length) {
      const rawFontSize =
        STAND_LABEL_STYLE.baseSize +
        (exportZoom + STAND_LABEL_STYLE.zoomBias - STAND_LABEL_STYLE.referenceZoom) * STAND_LABEL_STYLE.zoomStep;
      const fontSize = Math.min(STAND_LABEL_STYLE.maxSize, Math.max(STAND_LABEL_STYLE.minSize, rawFontSize)) * STROKE_SCALE;
      const tipGap = STAND_LABEL_STYLE.tipGap * STROKE_SCALE;
      const padX = STAND_LABEL_STYLE.paddingX * STROKE_SCALE;
      const padY = STAND_LABEL_STYLE.paddingY * STROKE_SCALE;
      const textHeight = fontSize * 1.2;
      const labelsSvg = standLabels.map(label => {
        const pt = toSvg(label.lng, label.lat);
        const estWidth = label.ref.length * fontSize * 0.62;
        const anchor = label.placement === 'tip-right' ? 'start' : label.placement === 'tip-left' ? 'end' : 'middle';
        const offsetX = label.placement === 'tip-right' ? tipGap : label.placement === 'tip-left' ? -tipGap : 0;
        const rectX =
          label.placement === 'tip-left'
            ? offsetX - estWidth - padX
            : label.placement === 'tip-right'
              ? offsetX - padX
              : -estWidth / 2 - padX;
        const rotateAttr = Math.abs(label.angleDeg) > 0.1 ? ` rotate(${fmt(label.angleDeg)})` : '';
        return (
          `<g transform="translate(${fmt(pt.x)} ${fmt(pt.y)})${rotateAttr}">` +
          `<rect x="${fmt(rectX)}" y="${fmt(-textHeight / 2 - padY)}" width="${fmt(estWidth + padX * 2)}" height="${fmt(textHeight + padY * 2)}" rx="2" fill="#ffffff" fill-opacity="0.92"/>` +
          `<text x="${fmt(offsetX)}" y="0.5" text-anchor="${anchor}" dominant-baseline="central" fill="${STAND_LABEL_STYLE.text}" font-family="${MONO_FONT_FAMILY}" font-size="${fmt(fontSize)}" font-weight="500">${escapeHtml(label.ref)}</text>` +
          `</g>`
        );
      });
      layers.push(`<g id="layer-stand-labels">${labelsSvg.join('')}</g>`);
    }
  }

  if (highlightOverlays.length) {
    const elements: string[] = [];
    for (const overlay of highlightOverlays) {
      const color = overlay.color ?? MAP_OVERLAY_COLORS.clusterContext;
      if (overlay.geometry.type === 'Point') {
        const [lng, lat] = overlay.geometry.coordinates;
        const pt = toSvg(lng, lat);
        const r = (overlay.emphasis ? 6.5 : 4.5) * STROKE_SCALE;
        elements.push(
          `<circle cx="${fmt(pt.x)}" cy="${fmt(pt.y)}" r="${fmt(r)}" fill="${escapeHtml(color)}" stroke="#ffffff" stroke-width="${fmt(1.8 * STROKE_SCALE)}"/>`,
        );
      } else if (overlay.geometry.coordinates.length >= 2) {
        const strokeWidth = (overlay.emphasis ? 4.5 : 3.2) * STROKE_SCALE;
        const dash = overlay.dashed ? ` stroke-dasharray="${formatScaledDash([7, 5], strokeWidth)}"` : '';
        elements.push(
          `<polyline fill="none" stroke="${escapeHtml(color)}" stroke-width="${fmt(strokeWidth)}" stroke-opacity="${overlay.emphasis ? '0.95' : '0.78'}" stroke-linecap="round" stroke-linejoin="round"${dash} points="${polylinePointsAttr(overlay.geometry.coordinates, toSvg)}"/>`,
        );
      }
    }
    if (elements.length) layers.push(`<g id="layer-highlights">${elements.join('')}</g>`);
  }

  const flight = flightPresentation(flights, spreadRoutes, exportZoom);
  const route = routePresentation(routes, spreadRoutes, exportZoom);
  const comparison = buildComparisonTrafficData(comparisonTrajectories, input.selectedComparisonKey);

  function line(item: DeckPathDatum | ComparisonPathDatum, halo = false, corridor = false): string {
    const outline = halo && 'haloWidth' in item;
    const baseWidth = outline ? item.haloWidth : corridor ? Math.max(item.width, 2.2) : item.width;
    const strokeWidth = baseWidth * STROKE_SCALE;
    const alpha = outline ? item.haloAlpha : corridor ? Math.max(item.color[3], 195) : item.color[3];
    const dash = !outline && item.dash ? formatScaledDash(item.dash, strokeWidth) : '';
    return `<polyline fill="none" stroke="${outline ? '#ffffff' : rgb(item.color)}" stroke-width="${fmt(strokeWidth)}" stroke-opacity="${fmt(alpha / 255)}" stroke-linecap="round" stroke-linejoin="round"${dash ? ` stroke-dasharray="${dash}"` : ''} points="${polylinePointsAttr(item.path, toSvg)}"/>`;
  }
  function paths(data: DeckPathDatum[], arrows: DeckArrowDatum[], corridor: boolean): string[] {
    const halos = corridor ? [] : data.map(item => line(item, true, false));
    return [
      ...halos,
      ...data.map(item => line(item, false, corridor)),
      ...arrows.map(arrow => {
        const pt = toSvg(...arrow.position);
        return `<path transform="translate(${fmt(pt.x)} ${fmt(pt.y)}) rotate(${fmt(-arrow.angle)})" d="M-5.5,-5.8 L6.6,0 L-5.5,5.8 L-2.2,0 Z" fill="${rgb(arrow.color)}" fill-opacity="${fmt(arrow.color[3] / 255)}" stroke="#ffffff" stroke-width="${fmt(2.2 * STROKE_SCALE)}" stroke-linejoin="round" paint-order="stroke fill"/>`;
      }),
    ];
  }
  function dot(item: ComparisonPointDatum & { radius?: number }): string {
    const pt = toSvg(...item.position);
    return `<circle cx="${fmt(pt.x)}" cy="${fmt(pt.y)}" r="${fmt((item.radius ?? 3.5) * STROKE_SCALE)}" fill="#ffffff" stroke="${rgb(item.color)}" stroke-opacity="${fmt(item.color[3] / 255)}" stroke-width="${fmt(1.6 * STROKE_SCALE)}"/>`;
  }
  function badge(item: ComparisonPointDatum): string {
    return renderFlightBadgeSvg(toSvg(...item.position), item.label ?? '', rgb(item.color), 9, item.color[3] / 255);
  }
  function group(id: string, items: string[]): void {
    if (items.length) layers.push(`<g id="layer-${id}">${items.join('')}</g>`);
  }

  group('routes', paths(route.routeAllData, route.routeArrows, route.useRouteCorridor));
  group('flights', [
    ...paths(flight.flightPathData, flight.flightArrows, flight.useFlightCorridor),
    ...flight.flightTrajData.map(item => line(item)),
    ...flight.flightDotData.map(dot),
    ...flight.flightOriginData.map(badge),
  ]);
  group('comparisons', [
    ...comparison.comparisonPaths.map(item => line(item)),
    ...comparison.comparisonDots.map(dot),
    ...comparison.comparisonOrigins.map(badge),
  ]);

  let defs = '';
  let finalHeight = height;
  if (includeAnnotations) {
    const corridorLegends: CorridorLegendSpec[] = [];
    if (route.useRouteCorridor && route.corridorMaxCount > 0) {
      corridorLegends.push({
        id: 'annotation-corridor-legend',
        gradientId: 'corridor-heatmap',
        label: '路径频次（对数）',
        maxCount: route.corridorMaxCount,
      });
    }
    if (flight.useFlightCorridor && flight.corridorMaxCount > 0) {
      corridorLegends.push({
        id: corridorLegends.length ? 'annotation-flight-corridor-legend' : 'annotation-corridor-legend',
        gradientId: corridorLegends.length ? 'corridor-heatmap-flight' : 'corridor-heatmap',
        label: '航班频次（对数）',
        maxCount: flight.corridorMaxCount,
      });
    }
    const annotations = renderAnnotationsSvg(width, height, meanLat, scale, corridorLegends);
    defs = annotations.defs;
    finalHeight = annotations.totalHeight;
    if (annotations.layer) layers.push(annotations.layer);
  }

  const svg = [
    `<?xml version="1.0" encoding="UTF-8"?>`,
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${finalHeight}" viewBox="0 0 ${width} ${finalHeight}">`,
    defs,
    `<rect width="${width}" height="${finalHeight}" fill="#ffffff"/>`,
    ...layers,
    `</svg>`,
  ].join('');

  return { svg, width, height: finalHeight };
}

function formatExportTimestamp(date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}-${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}`;
}

function sanitizeFilenameSegment(raw: string | undefined | null, fallback: string): string {
  const cleaned = (raw ?? '').trim().replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-+|-+$/g, '');
  return cleaned || fallback;
}

export function buildExportFilename(
  input: AirportMapExportInput,
  format: MapExportFormat,
  date = new Date(),
): string {
  const airport = sanitizeFilenameSegment(input.state.graph_id, 'airport');
  const visibleRouteCount = [...input.routes.values()].filter(entry => entry.visible).length;
  const visibleFlightCount = [...input.flights.values()].filter(
    entry => entry.trajectoryVisible || (entry.pathVisible && Boolean(entry.geometry.path)),
  ).length;
  const visibleFlightPathCount = [...input.flights.values()].filter(
    entry => entry.pathVisible && Boolean(entry.geometry.path),
  ).length;

  let scene = 'graph';
  if (input.comparisonTrajectories.size > 0) {
    scene = `compare-${input.comparisonTrajectories.size}`;
  } else if (visibleRouteCount > 0) {
    scene =
      input.spreadRoutes && visibleRouteCount >= 6
        ? `routes-corridor-${visibleRouteCount}`
        : `routes-${visibleRouteCount}`;
  } else if (visibleFlightCount > 0) {
    scene =
      input.spreadRoutes && visibleFlightPathCount >= 6
        ? `flights-corridor-${visibleFlightCount}`
        : `flights-${visibleFlightCount}`;
  } else if (input.visibility.sourceEdges && input.sourceEdges?.features.length) {
    scene = 'graph-sources';
  }

  return `${airport}-${scene}-${formatExportTimestamp(date)}.${format}`;
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Exports the full airport map as either a vector SVG or a high-resolution (2x, ~4800px) PNG. */
export async function exportAirportMap(
  input: AirportMapExportInput,
  format: MapExportFormat,
  pngScale = 2,
): Promise<AirportMapExportResult> {
  const { svg, width, height } = buildAirportMapSvg(input);
  const filename = buildExportFilename(input, format);
  const svgBlob = new Blob([svg], { type: 'image/svg+xml;charset=utf-8' });

  if (format === 'svg') {
    triggerBlobDownload(svgBlob, filename);
    return { filename, width, height };
  }

  const svgUrl = URL.createObjectURL(svgBlob);
  try {
    const image = await new Promise<HTMLImageElement>((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error('无法将机场图 SVG 光栅化为 PNG'));
      img.src = svgUrl;
    });
    const effectiveScale = Math.min(pngScale, MAX_PNG_DIMENSION / Math.max(width, height, 1));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(width * effectiveScale);
    canvas.height = Math.round(height * effectiveScale);
    const context = canvas.getContext('2d');
    if (!context) throw new Error('浏览器不支持 Canvas 2D 渲染上下文');
    context.imageSmoothingEnabled = true;
    context.imageSmoothingQuality = 'high';
    context.fillStyle = '#ffffff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const pngBlob = await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob(blob => {
        if (blob) resolve(blob);
        else reject(new Error('PNG 图像编码失败'));
      }, 'image/png');
    });
    triggerBlobDownload(pngBlob, filename);
    return { filename, width: canvas.width, height: canvas.height };
  } finally {
    URL.revokeObjectURL(svgUrl);
  }
}
