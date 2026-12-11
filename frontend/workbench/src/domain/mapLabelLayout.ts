/** Screen-space label layout, independent of rendering and flight state. */
export interface LabelRect { x: number; y: number; width: number; height: number }
export interface LabelPoint { id: string; x: number; y: number; radius: number }
export interface LabelCandidate extends LabelPoint {
  text: string;
  width: number;
  height: number;
  priority: number;
  required: boolean;
}
export interface LabelPlacement extends LabelCandidate { box: LabelRect; corner: number; leader: boolean }
export interface LabelSegment { from: [number, number]; to: [number, number] }
export interface LabelLayoutOptions {
  width: number; height: number; gap: number; pointGap: number;
  points: LabelPoint[]; segments: LabelSegment[]; background: LabelRect[];
  previous?: ReadonlyMap<string, number>;
}
export function rectsOverlap(a: LabelRect, b: LabelRect, gap = 0): boolean {
  return a.x < b.x + b.width + gap && a.x + a.width + gap > b.x
    && a.y < b.y + b.height + gap && a.y + a.height + gap > b.y;
}
/** Uniform grid bounds candidate checks to nearby obstacles. */
class RectIndex<T> {
  private cells = new Map<string, T[]>();
  private bounds: (item: T) => LabelRect;
  private size: number;
  constructor(bounds: (item: T) => LabelRect, size = 64) { this.bounds = bounds; this.size = size; }
  private keys(rect: LabelRect): string[] {
    const keys: string[] = [];
    for (let x = Math.floor(rect.x / this.size); x <= Math.floor((rect.x + rect.width) / this.size); x++) {
      for (let y = Math.floor(rect.y / this.size); y <= Math.floor((rect.y + rect.height) / this.size); y++) keys.push(`${x}:${y}`);
    }
    return keys;
  }
  add(item: T) { for (const key of this.keys(this.bounds(item))) { const cell = this.cells.get(key) ?? []; cell.push(item); this.cells.set(key, cell); } }
  some(rect: LabelRect, predicate: (item: T) => boolean): boolean {
    for (const key of this.keys(rect)) {
      for (const item of this.cells.get(key) ?? []) if (predicate(item)) return true;
    }
    return false;
  }
}
export function expandLabelRect(rect: LabelRect, gap: number): LabelRect {
  return { x: rect.x - gap, y: rect.y - gap, width: rect.width + 2 * gap, height: rect.height + 2 * gap };
}
/** Liang-Barsky intersection also handles vertical and zero-length segments. */
function crosses(rect: LabelRect, segment: LabelSegment): boolean {
  const [x, y] = segment.from;
  const dx = segment.to[0] - x, dy = segment.to[1] - y;
  let start = 0, end = 1;
  for (const [p, q] of [[-dx, x - rect.x], [dx, rect.x + rect.width - x], [-dy, y - rect.y], [dy, rect.y + rect.height - y]]) {
    if (p === 0) { if (q < 0) return false; continue; }
    const ratio = q / p;
    if (p < 0) start = Math.max(start, ratio); else end = Math.min(end, ratio);
    if (start > end) return false;
  }
  return true;
}
export function layoutMapLabels(candidates: LabelCandidate[], options: LabelLayoutOptions): LabelPlacement[] {
  const { width, height, gap, pointGap, previous } = options;
  const accepted = new RectIndex<LabelRect>(rect => rect);
  const obstacles = new RectIndex<LabelRect>(rect => rect);
  for (const point of options.points) obstacles.add({ x: point.x - point.radius, y: point.y - point.radius, width: point.radius * 2, height: point.radius * 2 });
  const backgrounds = new RectIndex<LabelRect>(rect => rect);
  options.background.forEach(rect => backgrounds.add(rect));
  // Clipped index bounds prevent off-screen segment endpoints producing huge grids.
  const segments = new RectIndex<LabelSegment>(segment => {
    const x = Math.max(-gap, Math.min(segment.from[0], segment.to[0]));
    const y = Math.max(-gap, Math.min(segment.from[1], segment.to[1]));
    return { x, y, width: Math.max(0, Math.min(width + gap, Math.max(segment.from[0], segment.to[0])) - x),
      height: Math.max(0, Math.min(height + gap, Math.max(segment.from[1], segment.to[1])) - y) };
  });
  options.segments.filter(segment => crosses({ x: 0, y: 0, width, height }, segment)).forEach(segment => segments.add(segment));
  const placements: LabelPlacement[] = [];
  // Stable input order breaks priority ties; real sequence numbers are never rewritten.
  for (const item of [...candidates].sort((a, b) => b.priority - a.priority)) {
    if (!Number.isFinite(item.x + item.y) || item.x < 0 || item.y < 0 || item.x > width || item.y > height || item.width > width || item.height > height) continue;
    const offset = item.radius + pointGap;
    const boxes = [
      { x: item.x + offset, y: item.y - offset - item.height },
      { x: item.x - offset - item.width, y: item.y - offset - item.height },
      { x: item.x + offset, y: item.y + offset },
      { x: item.x - offset - item.width, y: item.y + offset },
    ].map(box => ({ ...box, width: item.width, height: item.height }));
    const hint = previous?.get(item.id);
    const order = hint === undefined ? [0, 1, 2, 3] : [hint, ...[0, 1, 2, 3].filter(index => index !== hint)];
    let corner = order.find(index => {
      const box = boxes[index];
      if (box.x < 0 || box.y < 0 || box.x + box.width > width || box.y + box.height > height) return false;
      const padded = expandLabelRect(box, gap);
      if (accepted.some(padded, other => rectsOverlap(box, other, gap))) return false;
      if (obstacles.some(padded, other => rectsOverlap(box, other, gap))) return false;
      if (segments.some(padded, segment => crosses(padded, segment))) return false;
      return item.priority >= 3 || !backgrounds.some(padded, other => rectsOverlap(box, other, gap));
    });
    let leader = false;
    if (corner === undefined && item.required) {
      corner = 0;
      boxes[0] = { ...boxes[0], x: Math.max(0, Math.min(width - item.width, boxes[0].x)), y: Math.max(0, Math.min(height - item.height, boxes[0].y)) };
      // Required labels are processed first; fallback never covers another label.
      if (accepted.some(expandLabelRect(boxes[0], gap), other => rectsOverlap(boxes[0], other, gap))) continue;
      leader = true;
    }
    if (corner === undefined) continue;
    const box = boxes[corner];
    accepted.add(box);
    placements.push({ ...item, box, corner, leader });
  }
  return placements;
}
