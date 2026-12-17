import { prepareSnapshot } from './airportScene';
import { exportAnnotations } from './exportAnnotations';
import { resolveExportViewport } from './exportViewport';
import { getMapLabelStyle } from './mapLabelStyle';
import { headlessStyle } from './sceneStyle';
import type { MapSceneInput } from './sceneInput';
import { renderSvgBatches, renderSvgStands } from './svgSceneRenderer';

export type { MapVisibility as AirportMapExportVisibility } from './sceneInput';

export interface AirportMapExportInput extends MapSceneInput {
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

const MAX_PNG_DIMENSION = 8192;

export function buildAirportMapSvg(input: AirportMapExportInput): AirportMapSvgResult {
  const style = typeof getComputedStyle === 'undefined' ? headlessStyle : getMapLabelStyle();
  const snapshot = prepareSnapshot(input, style);
  const viewport = resolveExportViewport(input.state, snapshot);
  if (!viewport) {
    return {
      svg: '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="800" viewBox="0 0 1200 800"><rect width="1200" height="800" fill="#ffffff"/></svg>',
      width: 1200,
      height: 800,
    };
  }

  const { width, height, meanLat, scale, zoom, toSvg } = viewport;
  const scene = snapshot.atZoom(zoom);
  const layers = renderSvgBatches(scene.batches, toSvg);
  if (scene.stands.length) layers.push(renderSvgStands(scene.stands, style, zoom, toSvg));
  let defs = '';
  let finalHeight = height;
  if (input.includeAnnotations) {
    const annotations = exportAnnotations(width, height, meanLat, scale, scene);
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
