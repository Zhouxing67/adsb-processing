import type { WebMercatorViewport } from '@deck.gl/core';
import type { SourceEdgeFeature } from '@/api/types';
import { SOURCE_EDGE_COLORS, SOURCE_TYPE_LABELS } from '@/domain/palette';
import { pointToSegmentDistancePx } from './deckViewport';
import { escapeHtml } from './mapFormatting';

export interface SourceEdgeStyleSpec {
  color: string;
  weight: number;
  opacity: number;
  dashArray: [number, number];
}

export function sourceEdgeTooltip(feature: SourceEdgeFeature): string {
  const p = feature.properties;
  const typeLabel = SOURCE_TYPE_LABELS[p.source_type] ?? p.source_type;
  const details = [
    typeLabel,
    p.aeroway,
    p.ref,
    p.osm_way_id ? `way ${p.osm_way_id}` : null,
  ].filter(Boolean);
  const suffix = details.length ? `<br>${details.map(escapeHtml).join('<br>')}` : '';
  return `<strong>来源线 ${escapeHtml(p.source_id)}</strong>${suffix}`;
}

export function sourceEdgeStyle(
  feature: SourceEdgeFeature,
  selectedSourceId: string | null,
): SourceEdgeStyleSpec {
  const p = feature.properties;
  const isSelected = selectedSourceId === p.source_id;
  const baseColor =
    p.source_type === 'manual'
      ? SOURCE_EDGE_COLORS.manual
      : p.derived_edge_count === 0
        ? SOURCE_EDGE_COLORS.unreferenced
        : SOURCE_EDGE_COLORS.osm;
  return {
    color: isSelected ? SOURCE_EDGE_COLORS.selected : baseColor,
    weight: isSelected ? 4.5 : p.derived_edge_count === 0 ? 3.2 : 2.6,
    opacity: isSelected ? 0.95 : 0.82,
    dashArray: isSelected ? [8, 5] : [6, 5],
  };
}

export function findOverlappingSourceEdges(
  viewport: WebMercatorViewport,
  features: SourceEdgeFeature[],
  clickPt: [number, number],
  tolerancePx = 10,
): SourceEdgeFeature[] {
  const hits: Array<{ feature: SourceEdgeFeature; dist: number }> = [];

  for (const feature of features) {
    const coords = feature.geometry.coordinates;
    if (coords.length < 2) continue;
    let minDist = Infinity;
    for (let i = 0; i < coords.length - 1; i += 1) {
      const a = viewport.project([coords[i][0], coords[i][1]]);
      const b = viewport.project([coords[i + 1][0], coords[i + 1][1]]);
      const dist = pointToSegmentDistancePx(clickPt, [a[0], a[1]], [b[0], b[1]]);
      if (dist < minDist) minDist = dist;
    }
    if (minDist <= tolerancePx) {
      hits.push({ feature, dist: minDist });
    }
  }

  hits.sort((a, b) => a.dist - b.dist || a.feature.properties.source_id.localeCompare(b.feature.properties.source_id));
  return hits.map(item => item.feature);
}
