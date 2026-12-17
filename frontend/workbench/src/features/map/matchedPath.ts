import type { MapFlightEntry } from '@/api/types';
import { flattenPathCoordinates } from '@/domain/edgeGeometryIndex';
import { canonicalSegmentKey, segmentScreenAngleDegrees } from '@/domain/geometry';
import type { RgbaColor } from '@/domain/palette';

type Point = [number, number];
const LAT = 111320;
const mix = (a: number, b: number, t: number) => a + (b - a) * t;

// Count flights, not traversals. Work on connected runs so no synthetic link spans a gap.
export function collectMatches(flights: Map<string, MapFlightEntry>, spread: boolean) {
  const paths = new Map<string, Point[][]>();
  const counts = new Map<string, number>();
  for (const [key, entry] of flights) {
    if (!entry.pathVisible) continue;
    const lines = flattenPathCoordinates(entry.geometry.path).filter(line =>
      line.some(p => p[0] !== line[0][0] || p[1] !== line[0][1]));
    if (lines.length) paths.set(key, lines);
  }
  if (spread && paths.size > 1) {
    for (const lines of paths.values()) {
      const seen = new Set<string>();
      for (const line of lines) {
        for (let i = 1; i < line.length; i++) seen.add(canonicalSegmentKey([line[i - 1], line[i]]).key);
      }
      for (const id of seen) counts.set(id, (counts.get(id) ?? 0) + 1);
    }
  }
  return { paths, counts };
}

// Use the flight key, independent of table sorting or the current selection.
export function fiberLane(key: string) {
  let hash = 0;
  for (let i = 0; i < key.length; i++) hash = Math.imul(hash, 31) + key.charCodeAt(i);
  return Math.imul(hash, 0x9e3779b9) / 2147483648;
}

function distances(line: Point[]) {
  const lng = LAT * Math.cos(line[0][1] * Math.PI / 180);
  const d = new Float64Array(line.length);
  for (let i = 1; i < line.length; i++) {
    d[i] = d[i - 1] + Math.hypot((line[i][0] - line[i - 1][0]) * lng, (line[i][1] - line[i - 1][1]) * LAT);
  }
  return { d, lng, length: d[line.length - 1] };
}

// Fixed metre units keep both renderers on the same curve without retessellating on zoom.
// Sample by distance so a dense cluster of graph vertices cannot pull the curve sideways.
export function matchedLine(line: Point[], counts: Map<string, number>, lane: number, single: boolean) {
  const { d, lng, length } = distances(line);
  if (!Number.isFinite(length) || !length) return line;
  const n = Math.max(4, Math.min(8192, Math.ceil(length / (single ? 6 : 24))));
  const step = length / n;
  const x = new Float64Array(n + 1), y = new Float64Array(n + 1), width = new Float64Array(n + 1);
  let edge = 0, radius = 0;
  for (let i = 0; i <= n; i++) {
    const s = Math.min(length, i * step);
    if (!edge || s > d[edge]) {
      do { edge++; } while (edge < line.length - 1 && (d[edge] < s || d[edge] === d[edge - 1]));
      if (counts.size) {
        const id = canonicalSegmentKey([line[edge - 1], line[edge]]).key;
        radius = Math.min(54, 8.5 * Math.sqrt((counts.get(id) ?? 1) - 1));
      }
    }
    const a = line[edge - 1], b = line[edge];
    const t = (s - d[edge - 1]) / (d[edge] - d[edge - 1] || 1);
    x[i] = mix(a[0], b[0], t) * lng;
    y[i] = mix(a[1], b[1], t) * LAT;
    width[i] = radius;
  }
  const path: Point[] = [line[0]];
  for (let i = 1; i < n; i++) {
    const s = Math.min(length, i * step);
    const ramp = Math.sin(Math.PI / 2 * Math.min(1, s / 170, (length - s) / 170));
    const dx = x[i + 1] - x[i - 1], dy = y[i + 1] - y[i - 1];
    const norm = Math.hypot(dx, dy) || 1;
    const bendX = x[i + 1] + x[i - 1] - 2 * x[i], bendY = y[i + 1] + y[i - 1] - 2 * y[i];
    let offset = 0;
    if (counts.size) {
      let sum = 0;
      for (let j = -5; j <= 5; j++) sum += (6 - Math.abs(j)) * width[Math.max(0, Math.min(n, i + j))];
      const wave = .11 * Math.sin(s / 270 + lane * 17) + .055 * Math.sin(s / 105 + lane * 29);
      const delta = sum / 36 * (.96 * lane + wave) * ramp;
      // Reduce displacement in tight turns to avoid folding the inside of a bundle.
      offset = delta / Math.hypot(1, 1.55 * delta * Math.hypot(bendX, bendY) / (step * step));
    }
    const reach = single ? Math.min(5, i, n - i) : 1;
    let px = x[i], py = y[i];
    for (let k = 1; k <= reach; k++) {
      const weight = (reach + 1 - k) / ((reach + 1) ** 2);
      px += (x[i - k] + x[i + k] - 2 * x[i]) * weight;
      py += (y[i - k] + y[i + k] - 2 * y[i]) * weight;
    }
    path.push([(px - dy / norm * offset)/lng, (py + dx / norm * offset)/LAT]);
  }
  path.push(line[line.length - 1]);
  // Smooth the displaced curve as well as the centerline at splits and merges.
  if (counts.size) {
    let previous = path[0];
    for (let i = 1; i < n; i++) {
      const current = path[i], next = path[i + 1];
      path[i] = [(previous[0] + 2 * current[0] + next[0]) / 4, (previous[1] + 2 * current[1] + next[1]) / 4];
      previous = current;
    }
  }
  return path;
}

export function directionMarks({ path, color }: { path: Point[]; color: RgbaColor }) {
  const { d, length } = distances(path);
  const count = length < 100 ? 0 : Math.max(1, Math.min(7, Math.round(length / 480)));
  let i = 1;
  return Array.from({ length: count }, (_, index) => {
    const s = length * (index + 1) / (count + 1);
    while (d[i] < s) i++;
    const a = path[i - 1], b = path[i], t = (s - d[i - 1]) / (d[i] - d[i - 1]);
    return { position: [mix(a[0], b[0], t), mix(a[1], b[1], t)] as Point,
      angle: -segmentScreenAngleDegrees(a, b), color };
  });
}
