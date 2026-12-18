const EARTH_EQUATOR_CIRCUMFERENCE_M = 2 * Math.PI * 6_378_137;

const MONO_FONT_FAMILY = "'Cascadia Mono', 'JetBrains Mono', Consolas, 'Courier New', monospace";

function fmt(value: number): string {
  return Number.isFinite(value) ? value.toFixed(2) : '0';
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

export function exportAnnotations(
  width: number,
  baseHeight: number,
  meanLat: number,
  scale: number,
) {
  const marginX = Math.min(48, Math.max(16, Math.round(width * 0.04)));
  const marginBottom = 28;
  const availW = Math.max(120, width - marginX * 2);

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
    const totalHeight = Math.round(baseHeight + boxH + marginBottom + 16);
    const boxX = Math.max(marginX, width - marginX - boxW);
    const boxY = totalHeight - marginBottom - boxH;
    const x1 = boxX + (boxW - barPx) / 2;
    const x2 = x1 + barPx;
    const y = boxY + 34;
    const tick = 8;
    const bar = (
      `<g id="annotation-scale-bar" data-scale-meters="${scaleMeters}">` +
      `<rect x="${fmt(boxX)}" y="${fmt(boxY)}" width="${fmt(boxW)}" height="${fmt(boxH)}" rx="6" fill="#ffffff" fill-opacity="0.94" stroke="#cbd5e1" stroke-width="1.2"/>` +
      `<line x1="${fmt(x1)}" y1="${fmt(y)}" x2="${fmt(x2)}" y2="${fmt(y)}" stroke="#334155" stroke-width="2.6" stroke-linecap="square"/>` +
      `<line x1="${fmt(x1)}" y1="${fmt(y - tick)}" x2="${fmt(x1)}" y2="${fmt(y + 1)}" stroke="#334155" stroke-width="2"/>` +
      `<line x1="${fmt(x2)}" y1="${fmt(y - tick)}" x2="${fmt(x2)}" y2="${fmt(y + 1)}" stroke="#334155" stroke-width="2"/>` +
      `<text x="${fmt((x1 + x2) / 2)}" y="${fmt(boxY + 21)}" text-anchor="middle" fill="#334155" font-family="${MONO_FONT_FAMILY}" font-size="18" font-weight="600">${labelText}</text>` +
      `</g>`
    );
    return { layer: `<g id="layer-annotations">${bar}</g>`, totalHeight };
  }
  return { layer: '', totalHeight: baseHeight };
}
