import { resolveIntermediateNodeColor } from './graphLayers';
import type {
  MapFlightEntry,
  MapRouteEntry,
  SourceEdgeFeatureCollection,
  WorkbenchState,
} from '../../api/types';
import { RUNWAY_INTERFACE_COLOR, type RgbaColor } from '../../domain/palette';
import { flightPresentation, routePresentation, buildComparisonTrafficData,
  type DeckPathDatum, type DeckArrowDatum, type ComparisonPathDatum, type ComparisonPointDatum } from './trafficLayerData';
import type { RouteComparisonTrajectory } from '@/api/types';
import {
  partitionAirportGraph,
  resolveEdgeColor,
  resolveEdgeWeight,
  resolveParkingColor,
} from './graphLayers';
import { escapeHtml } from './mapFormatting';
import type { PathCollectionLike } from './pathOverlay';

export interface AirportMapExportVisibility {
  taxiways: boolean;
  runways: boolean;
  runwayInterfaces: boolean;
  parking: boolean;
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
  visibility: AirportMapExportVisibility;
  colorByCluster: boolean;
  spreadRoutes: boolean;
}

export interface AirportMapSvgResult {
  svg: string;
  width: number;
  height: number;
}

export type MapExportFormat = 'png' | 'svg';

const LOGICAL_LONG_SIDE = 2400;
const CANVAS_PADDING = 80;
const STROKE_SCALE = 1.15;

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

function rgb([r, g, b]: RgbaColor) {
  return '#' + [r, g, b].map(channel => channel.toString(16).padStart(2, '0')).join('');
}

function renderFlightBadgeSvg(
  pt: MercatorPoint,
  label: string,
  color: string,
  radius: number,
  opacity = 1,
): string {
  return (
    `<g transform="translate(${fmt(pt.x)} ${fmt(pt.y)})" opacity="${fmt(opacity)}">` +
    `<circle r="${fmt(radius)}" fill="${escapeHtml(color)}" stroke="#ffffff" stroke-width="2"/>` +
    `<text x="0" y="0.5" text-anchor="middle" dominant-baseline="central" fill="#ffffff" font-family="system-ui, -apple-system, 'Segoe UI', sans-serif" font-size="${fmt(radius * 1.1)}" font-weight="700">${escapeHtml(label)}</text>` +
    `</g>`
  );
}

/** Builds a pure white-background, full-airport SVG matching the currently visible layers and overlays. */
export function buildAirportMapSvg(input: AirportMapExportInput): AirportMapSvgResult {
  const {
    state,
    flights,
    routes,
    comparisonTrajectories,
    sourceEdges,
    visibility,
    colorByCluster,
    spreadRoutes,
  } = input;

  let minX = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let minY = Number.POSITIVE_INFINITY;
  let maxY = Number.NEGATIVE_INFINITY;

  const includeCoord = (lng: number, lat: number) => {
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;
    const pt = projectMercator(lng, lat);
    if (pt.x < minX) minX = pt.x;
    if (pt.x > maxX) maxX = pt.x;
    if (pt.y < minY) minY = pt.y;
    if (pt.y > maxY) maxY = pt.y;
  };

  for (const edge of state.edges.features) {
    for (const [lng, lat] of edge.geometry.coordinates) {
      includeCoord(lng, lat);
    }
  }
  for (const node of state.nodes.features) {
    const [lng, lat] = node.geometry.coordinates;
    includeCoord(lng, lat);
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

  const toSvg = (lng: number, lat: number): MercatorPoint => {
    const pt = projectMercator(lng, lat);
    return {
      x: CANVAS_PADDING + (pt.x - minX) * scale,
      y: CANVAS_PADDING + (pt.y - minY) * scale,
    };
  };

  // Approximate Leaflet zoom level corresponding to the logical SVG pixel scale
  const exportZoom = Math.max(12, Math.min(20, Math.log2(scale / 256)));
  const hasOverlay = flights.size > 0 || routes.size > 0 || comparisonTrajectories.size > 0;
  const edgeOpacity = hasOverlay ? 0.34 : 0.86;
  const partition = partitionAirportGraph(state);

  const layers: string[] = [];

  if (visibility.sourceEdges && sourceEdges?.features.length) {
    const elements: string[] = [];
    for (const feature of sourceEdges.features) {
      const coords = feature.geometry.coordinates;
      if (coords.length < 2) continue;
      const derived = (feature.properties.derived_edge_count ?? 0) > 0;
      const stroke = derived ? '#147a6e' : '#0f766e';
      const opacity = derived ? 0.45 : 0.72;
      elements.push(
        `<polyline fill="none" stroke="${stroke}" stroke-width="${fmt(2.2 * STROKE_SCALE)}" stroke-opacity="${fmt(opacity)}" stroke-dasharray="6 5" stroke-linecap="round" stroke-linejoin="round" points="${polylinePointsAttr(coords, toSvg)}"/>`,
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
      const endpointOpacity = hasOverlay ? 0.45 : 0.92;
      const circles = partition.parkingEndpointNodes.map(({ feature, clusterId }) => {
        const [lng, lat] = feature.geometry.coordinates;
        const pt = toSvg(lng, lat);
        const fill = resolveParkingColor(clusterId, colorByCluster);
        return `<circle cx="${fmt(pt.x)}" cy="${fmt(pt.y)}" r="${fmt(3.8 * STROKE_SCALE)}" fill="${escapeHtml(fill)}" fill-opacity="${fmt(endpointOpacity)}" stroke="#ffffff" stroke-width="1.2"/>`;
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
      return `<circle cx="${fmt(pt.x)}" cy="${fmt(pt.y)}" r="${fmt(radius)}" fill="${escapeHtml(fill)}" fill-opacity="0.88" stroke="#ffffff" stroke-width="1.1"/>`;
    });
    layers.push(`<g id="layer-intermediate-nodes">${circles.join('')}</g>`);
  }

  if (visibility.runwayInterfaces && partition.runwayInterfaceNodes.length) {
    const size = 18;
    const half = size / 2;
    const badges = partition.runwayInterfaceNodes.map(node => {
      const [lng, lat] = node.geometry.coordinates;
      const pt = toSvg(lng, lat);
      return (
        `<g transform="translate(${fmt(pt.x)} ${fmt(pt.y)})">` +
        `<rect x="${-half}" y="${-half}" width="${size}" height="${size}" rx="3.5" fill="${RUNWAY_INTERFACE_COLOR}" stroke="#ffffff" stroke-width="1.5"/>` +
        `<text x="0" y="0.5" text-anchor="middle" dominant-baseline="central" fill="#ffffff" font-family="system-ui, -apple-system, 'Segoe UI', sans-serif" font-size="11" font-weight="700">R</text>` +
        `</g>`
      );
    });
    layers.push(`<g id="layer-runway-interfaces">${badges.join('')}</g>`);
  }

  const flight = flightPresentation(flights, spreadRoutes, exportZoom);
  const route = routePresentation(routes, spreadRoutes, exportZoom);
  const comparison = buildComparisonTrafficData(comparisonTrajectories, input.selectedComparisonKey);

  function line(item: DeckPathDatum | ComparisonPathDatum, halo = false) {
    const outline = halo && 'haloWidth' in item;
    const width = outline ? item.haloWidth : item.width;
    const alpha = outline ? item.haloAlpha : item.color[3];
    const dash = !outline && item.dash ? item.dash.join(' ') : '';
    return `<polyline fill="none" stroke="${outline ? '#ffffff' : rgb(item.color)}" stroke-width="${fmt(width * STROKE_SCALE)}" stroke-opacity="${fmt(alpha / 255)}" stroke-linecap="round" stroke-linejoin="round"${dash ? ` stroke-dasharray="${dash}"` : ''} points="${polylinePointsAttr(item.path, toSvg)}"/>`;
  }
  function paths(data: DeckPathDatum[], arrows: DeckArrowDatum[], corridor: boolean) {
    const halos = corridor ? [] : data.map(item => line(item, true));
    return [...halos, ...data.map(item => line(item)), ...arrows.map(arrow => {
      const pt = toSvg(...arrow.position);
      return `<path transform="translate(${fmt(pt.x)} ${fmt(pt.y)}) rotate(${fmt(-arrow.angle)})" d="M-4,-5 L5,0 L-4,5 L-1,0Z" fill="${rgb(arrow.color)}" stroke="#ffffff" stroke-width="1"/>`;
    })];
  }
  function dot(item: ComparisonPointDatum & { radius?: number }) {
    const pt = toSvg(...item.position);
    return `<circle cx="${fmt(pt.x)}" cy="${fmt(pt.y)}" r="${item.radius ?? 3.5}" fill="#ffffff" stroke="${rgb(item.color)}" stroke-opacity="${fmt(item.color[3] / 255)}" stroke-width="1.5"/>`;
  }
  function badge(item: ComparisonPointDatum) {
    return renderFlightBadgeSvg(toSvg(...item.position), item.label ?? '', rgb(item.color), 9, item.color[3] / 255);
  }
  function group(id: string, items: string[]) {
    if (items.length) layers.push(`<g id="layer-${id}">${items.join('')}</g>`);
  }
  group('routes', paths(route.routeAllData, route.routeArrows, route.useRouteCorridor));
  group('flights', [...paths(flight.flightPathData, flight.flightArrows, flight.useFlightCorridor),
    ...flight.flightTrajData.map(item => line(item)),
    ...flight.flightDotData.map(dot), ...flight.flightOriginData.map(badge)]);
  group('comparisons', [...comparison.comparisonPaths.map(item => line(item)),
    ...comparison.comparisonDots.map(dot), ...comparison.comparisonOrigins.map(badge)]);

  const svg = [
    `<?xml version="1.0" encoding="UTF-8"?>`,
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`,
    `<rect width="${width}" height="${height}" fill="#ffffff"/>`,
    ...layers,
    `</svg>`,
  ].join('');

  return { svg, width, height };
}

function formatExportTimestamp(date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}-${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}`;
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
): Promise<void> {
  const { svg, width, height } = buildAirportMapSvg(input);
  const baseName = `airport-map-${formatExportTimestamp()}`;
  const svgBlob = new Blob([svg], { type: 'image/svg+xml;charset=utf-8' });

  if (format === 'svg') {
    triggerBlobDownload(svgBlob, `${baseName}.svg`);
    return;
  }

  const svgUrl = URL.createObjectURL(svgBlob);
  try {
    const image = await new Promise<HTMLImageElement>((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error('无法将机场图 SVG 光栅化为 PNG'));
      img.src = svgUrl;
    });
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(width * pngScale);
    canvas.height = Math.round(height * pngScale);
    const context = canvas.getContext('2d');
    if (!context) throw new Error('浏览器不支持 Canvas 2D 渲染上下文');
    context.fillStyle = '#ffffff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const pngBlob = await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob(blob => {
        if (blob) resolve(blob);
        else reject(new Error('PNG 图像编码失败'));
      }, 'image/png');
    });
    triggerBlobDownload(pngBlob, `${baseName}.png`);
  } finally {
    URL.revokeObjectURL(svgUrl);
  }
}
