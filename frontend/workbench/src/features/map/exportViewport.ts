import type { WorkbenchState } from '@/api/types';
import type { prepareSnapshot } from './airportScene';

const LOGICAL_LONG_SIDE = 2400;
const CANVAS_PADDING = 80;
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

export function resolveExportViewport(state: WorkbenchState, snapshot: ReturnType<typeof prepareSnapshot>) {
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

  snapshot.visitBounds(includeCoord);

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
    return null;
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

  // Deck uses a 512 px world at zoom 0. Traffic offsets use 256 px tiles.
  return { width, height, meanLat, scale, toSvg, zoom: Math.log2(scale / 512) };
}
