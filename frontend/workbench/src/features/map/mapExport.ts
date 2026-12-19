import { DEFAULT_LONG_SIDE, sizeError, type MapExportFormat, type MapExportOptions } from './exportSize';
import { prepareSnapshot } from './airportScene';
import { exportAnnotations } from './exportAnnotations';
import { resolveExportViewport } from './exportViewport';
import { getMapLabelStyle } from './mapLabelStyle';
import { headlessStyle } from './sceneStyle';
import type { MapSceneInput } from './sceneInput';
import { renderSvgBatches, renderSvgStands } from './svgSceneRenderer';

export type { MapVisibility as AirportMapExportVisibility } from './sceneInput';

export type { MapExportFormat } from './exportSize';
export type AirportMapExportInput = MapSceneInput & MapExportOptions;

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

// The viewBox remains in logical map units, including the optional scale bar.
// Only the outer viewport changes, so labels, line weights and arrows scale together.
function svgDocument(logicalWidth: number, logicalHeight: number, longSide: number, layers: string[]): AirportMapSvgResult {
  const longest = Math.max(logicalWidth, logicalHeight);
  const width = Math.max(1, Math.round(logicalWidth * longSide / longest));
  const height = Math.max(1, Math.round(logicalHeight * longSide / longest));
  const svg = [
    `<?xml version="1.0" encoding="UTF-8"?>`,
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${logicalWidth} ${logicalHeight}">`,
    `<rect width="${logicalWidth}" height="${logicalHeight}" fill="#ffffff"/>`,
    ...layers,
    `</svg>`,
  ].join('');
  return { svg, width, height };
}

export function buildAirportMapSvg(input: AirportMapExportInput, format: MapExportFormat = 'svg'): AirportMapSvgResult {
  const longSide = input.longSide ?? DEFAULT_LONG_SIDE[format];
  const error = sizeError(longSide, format);
  if (error) throw new RangeError(error);
  const style = typeof getComputedStyle === 'undefined' ? headlessStyle : getMapLabelStyle();
  const snapshot = prepareSnapshot(input, style);
  const viewport = resolveExportViewport(input.state, snapshot);
  if (!viewport) return svgDocument(1200, 800, longSide, []);

  const { width, height, meanLat, scale, zoom, toSvg } = viewport;
  const layers = renderSvgBatches(snapshot.batches, toSvg);
  if (snapshot.stands.length) layers.push(renderSvgStands(snapshot.stands, style, zoom, toSvg));
  let finalHeight = height;
  if (input.includeAnnotations) {
    const annotations = exportAnnotations(width, height, meanLat, scale);
    finalHeight = annotations.totalHeight;
    if (annotations.layer) layers.push(annotations.layer);
  }

  return svgDocument(width, finalHeight, longSide, layers);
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

  let scene = 'graph';
  if (input.comparisonTrajectories.size > 0) {
    scene = `compare-${input.comparisonTrajectories.size}`;
  } else if (visibleRouteCount > 0) {
    scene = `routes-${visibleRouteCount}`;
  } else if (visibleFlightCount > 0) {
    scene = `flights-${visibleFlightCount}`;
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

export async function exportAirportMap(
  input: AirportMapExportInput,
  format: MapExportFormat,
): Promise<AirportMapExportResult> {
  const { svg, width, height } = buildAirportMapSvg(input, format);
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
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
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
