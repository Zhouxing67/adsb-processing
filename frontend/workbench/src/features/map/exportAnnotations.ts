import { escapeHtml } from './mapFormatting';
import type { RgbaColor } from '@/domain/palette';
import { corridorFrequencyRatio, HEATMAP_STOPS, sampleCorridorColor } from './trafficLayerData';
import type { prepareSnapshot } from './airportScene';

const EARTH_EQUATOR_CIRCUMFERENCE_M = 2 * Math.PI * 6_378_137;

const UI_FONT_FAMILY = "'Segoe UI', 'Microsoft YaHei', Arial, Helvetica, sans-serif";
const MONO_FONT_FAMILY = "'Cascadia Mono', 'JetBrains Mono', Consolas, 'Courier New', monospace";

function fmt(value: number): string {
  return Number.isFinite(value) ? value.toFixed(2) : '0';
}

function rgb([r, g, b]: readonly [number, number, number] | RgbaColor): string {
  return '#' + [r, g, b].map(channel => channel.toString(16).padStart(2, '0')).join('');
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

export function exportAnnotations(width: number, height: number, meanLat: number, scale: number,
  { route, flight }: ReturnType<ReturnType<typeof prepareSnapshot>['atZoom']>) {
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
  return renderAnnotationsSvg(width, height, meanLat, scale, corridorLegends);
}
