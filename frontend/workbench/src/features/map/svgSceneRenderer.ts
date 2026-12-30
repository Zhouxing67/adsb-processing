import type { RgbaColor } from '@/domain/palette';
import { ARROW_PATH, type Attribute, type SceneBatch, type SceneRenderer } from './sceneBatch';
import { standMetrics, standPlacement, type SceneStyle } from './sceneStyle';
import type { StandLabelPoint } from './graphLayers';
import { escapeHtml } from './mapFormatting';

type Project = (lng: number, lat: number) => { x: number; y: number };

function value<T, V>(attr: Attribute<T, V>, datum: T): V {
  return typeof attr === 'function' ? (attr as (d: T) => V)(datum) : attr;
}

function paint(name: 'fill' | 'stroke', color: RgbaColor, opacity = 1) {
  return `${name}="${rgb(color)}" ${name}-opacity="${fmt(color[3] / 255 * opacity)}"`;
}

// Preserve public SVG group IDs while allowing one group to contain multiple GPU batches.
const groupIds: Record<string, string> = {
  'airport-parking': 'parking-edges', 'airport-parking-nodes': 'parking-endpoints',
  'airport-runway-interface-labels': 'runway-interfaces', 'airport-runway-threshold-labels': 'runway-labels',
};

function groupId(id: string) {
  if (id.startsWith('preview-')) return 'highlights';
  if (id.startsWith('traffic-comparison')) return 'comparisons';
  if (id.startsWith('traffic-flight-origin')) return 'flight-origins';
  if (id.startsWith('traffic-flight')) return 'flights';
  if (id.startsWith('traffic-match') && id.includes('-foreground')) return 'foreground';
  if (id.startsWith('traffic-match-paths')) return 'matched-paths';
  if (id.startsWith('traffic-match')) return 'matched-markers';
  return groupIds[id] ?? id.replace(/^airport-/, '');
}

export function renderSvgBatches(batches: SceneBatch[], project: Project) {
  const renderer: SceneRenderer<string> = {
    path: batch => batch.hitOnly ? '' : batch.data.map(d => {
      const width = Math.max(batch.widthMinPixels ?? 0, Math.min(batch.widthMaxPixels ?? Infinity, value(batch.getWidth, d)));
      const units = batch.getDashUnits && value(batch.getDashUnits, d);
      const dash = units && (units[0] || units[1])
        ? ` stroke-dasharray="${fmt(units[0] * width)} ${fmt(units[1] * width)}"` : '';
      const points = batch.getPath(d).map(coord => {
        const p = project(...coord);
        return `${fmt(p.x)},${fmt(p.y)}`;
      }).join(' ');
      return `<polyline fill="none" ${paint('stroke', value(batch.getColor, d), batch.opacity)} stroke-width="${fmt(width)}"${dash} stroke-linecap="round" stroke-linejoin="round" points="${points}"/>`;
    }).join(''),
    polygon: batch => batch.data.map(d => {
      const points = batch.getPolygon(d).map(coord => {
        const p = project(...coord);
        return `${fmt(p.x)},${fmt(p.y)}`;
      }).join(' ');
      const stroke = batch.getLineColor
        ? ` ${paint('stroke', value(batch.getLineColor, d), batch.opacity)} stroke-width="${fmt(batch.getLineWidth ? value(batch.getLineWidth, d) : 1)}"`
        : ' stroke="none"';
      return `<polygon ${paint('fill', value(batch.getFillColor, d), batch.opacity)}${stroke} points="${points}"/>`;
    }).join(''),
    circle: batch => batch.data.map(d => {
      const p = project(...batch.getPosition(d));
      return `<circle cx="${fmt(p.x)}" cy="${fmt(p.y)}" r="${fmt(value(batch.getRadius, d))}" ${paint('fill', value(batch.getFillColor, d))} ${paint('stroke', value(batch.getLineColor, d))} stroke-width="${fmt(value(batch.getLineWidth, d))}"/>`;
    }).join(''),
    arrow: batch => batch.data.map(d => {
      const p = project(...batch.getPosition(d));
      return `<path transform="translate(${fmt(p.x)} ${fmt(p.y)}) rotate(${fmt(-batch.getAngle(d))}) scale(${batch.getSize / 24}) translate(-12 -12)" d="${ARROW_PATH}" ${paint('fill', value(batch.getColor, d))}/>`;
    }).join(''),
    text: batch => batch.data.map(d => {
      const p = project(...batch.getPosition(d));
      const [dx, dy] = batch.getPixelOffset?.(d) ?? [0, 0];
      const text = batch.getText(d);
      const [px, py] = batch.backgroundPadding ?? [0, 0];
      const width = text.length * batch.getSize * 0.62 + 2 * px;
      const height = batch.getSize * 1.2 + 2 * py;
      const border = batch.getBorderColor ? `${paint('stroke', batch.getBorderColor)} stroke-width="${batch.getBorderWidth}"` : '';
      const rect = batch.getBackgroundColor
        ? `<rect x="${-width / 2}" y="${-height / 2}" width="${width}" height="${height}" ${paint('fill', batch.getBackgroundColor)} ${border}/>` : '';
      return `<g transform="translate(${fmt(p.x + dx)} ${fmt(p.y + dy)})">${rect}<text text-anchor="middle" dominant-baseline="central" ${paint('fill', batch.getColor)} font-family="${escapeHtml(batch.fontFamily)}" font-size="${batch.getSize}" font-weight="${batch.fontWeight}">${escapeHtml(text)}</text></g>`;
    }).join(''),
  };
  const groups = new Map<string, string[]>();
  for (const batch of batches) {
    const content = batch.render(renderer);
    if (!content) continue;
    const id = groupId(batch.id);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id)!.push(content);
  }
  return Array.from(groups, ([id, parts]) => `<g id="layer-${escapeHtml(id)}">${parts.join('')}</g>`);
}

export function renderSvgStands(labels: StandLabelPoint[], style: SceneStyle, zoom: number, project: Project) {
  const { stand } = style;
  const { fontSize, textHeight } = standMetrics(style, zoom);
  const items = labels.map(label => {
    const p = project(label.lng, label.lat);
    const width = label.ref.length * fontSize * 0.62;
    const { x, left, align } = standPlacement(label, stand.tipGap, width);
    const anchor = { left: 'start', right: 'end', center: 'middle' }[align];
    return `<g transform="translate(${fmt(p.x)} ${fmt(p.y)}) rotate(${fmt(label.angleDeg)})">` +
      `<rect x="${fmt(left - stand.paddingX)}" y="${fmt(-textHeight / 2 - stand.paddingY)}" width="${fmt(width + 2 * stand.paddingX)}" height="${fmt(textHeight + 2 * stand.paddingY)}" fill="${escapeHtml(stand.background)}"/>` +
      `<text x="${x}" text-anchor="${anchor}" dominant-baseline="central" fill="${escapeHtml(stand.text)}" font-family="${escapeHtml(style.numberFont)}" font-size="${fontSize}" font-weight="${stand.weight}">${escapeHtml(label.ref)}</text></g>`;
  });
  return `<g id="layer-stand-labels">${items.join('')}</g>`;
}

function fmt(value: number): string {
  return Number.isFinite(value) ? value.toFixed(2) : '0';
}

function rgb([r, g, b]: readonly [number, number, number] | RgbaColor): string {
  return '#' + [r, g, b].map(channel => channel.toString(16).padStart(2, '0')).join('');
}
