import { useCallback, useRef } from 'react';
import { expandLabelRect, layoutMapLabels, type LabelCandidate, type LabelPoint, type LabelSegment } from '@/domain/mapLabelLayout';
import type { NumberedObservationPick } from './deckViewport';
import type { MapLabelOverlay } from './mapLabelCanvas';
import { getMapLabelStyle, OBSERVATION_POINT_STYLE, type MapLabelStyle } from './mapLabelStyle';

/** Point picking stays in Deck. Only the unpickable text shares the label canvas. */
export function useObservationLabelRenderer(points: NumberedObservationPick[], selectedId: string | null,
  hoveredId: string | null, showNumbers: boolean): MapLabelOverlay {
  const latest = useRef({ points, selectedId, hoveredId, showNumbers });
  latest.current = { points, selectedId, hoveredId, showNumbers };
  const previous = useRef(new Map<string, number>());
  const measured = useRef({ style: undefined as MapLabelStyle | undefined, widths: new Map<string, number>() });
  return useCallback<MapLabelOverlay>((ctx, viewport, width, height, background) => {
    const state = latest.current;
    if (!state.points.length || (!state.showNumbers && !state.selectedId)) {
      previous.current.clear();
      return { protectedRects: [], draw() {} };
    }
    const style = getMapLabelStyle();
    const projected = state.points.map(point => {
      const [x, y] = viewport.project(point.position);
      return { ...point, x, y };
    });
    const visible = projected.filter(point => Number.isFinite(point.x + point.y)
      && point.x >= 0 && point.x <= width && point.y >= 0 && point.y <= height);
    const radius = (selected: boolean) => {
      const marker = selected ? OBSERVATION_POINT_STYLE.current : OBSERVATION_POINT_STYLE.normal;
      return marker.radius + marker.strokeWidth / 2;
    };
    const pointObstacles: LabelPoint[] = visible.map(point => ({ id: point.hoverId, x: point.x, y: point.y,
      radius: radius(point.observationId === state.selectedId) }));
    const segments: LabelSegment[] = [];
    for (let index = 1; index < projected.length; index++) {
      const from = projected[index - 1], to = projected[index];
      if (from.deleted || to.deleted) continue;
      if (Number.isFinite(from.x + from.y + to.x + to.y)) segments.push({ from: [from.x, from.y], to: [to.x, to.y] });
    }
    if (measured.current.style !== style) measured.current = { style, widths: new Map() };
    const candidates: LabelCandidate[] = [];
    for (const point of visible) {
      const selected = point.observationId === state.selectedId;
      const hovered = point.hoverId === state.hoveredId;
      if (!state.showNumbers && !selected) continue;
      ctx.font = `${selected ? style.currentWeight : style.weight} ${style.size}px ${style.numberFont}`;
      const text = point.deleted ? `已删除 ${point.sequence}` : String(point.sequence);
      const measurementKey = `${selected}:${text}`;
      let textWidth = measured.current.widths.get(measurementKey);
      if (textWidth === undefined) {
        textWidth = Math.ceil(ctx.measureText(text).width);
        measured.current.widths.set(measurementKey, textWidth);
      }
      candidates.push({ id: point.hoverId, x: point.x, y: point.y, radius: radius(selected),
        text, width: textWidth + 2 * style.paddingX,
        height: style.lineHeight + 2 * style.paddingY,
        priority: selected ? 4 : hovered ? 3 : point.sequence === 1 || point.sequence === state.points.length ? 2 : 1,
        required: selected });
    }
    const placements = layoutMapLabels(candidates, { width, height, gap: style.gap,
      pointGap: style.pointGap, points: pointObstacles, segments, background, previous: previous.current });
    previous.current = new Map(placements.map(label => [label.id, label.corner]));
    return {
      protectedRects: placements.filter(label => label.priority >= 3).map(label => expandLabelRect(label.box, style.gap)),
      draw() {
        ctx.save();
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        for (const label of placements) {
          const selected = label.required;
          const { box } = label;
          if (label.leader) {
            ctx.strokeStyle = selected ? style.currentText : style.text;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(label.x, label.y);
            ctx.lineTo(Math.max(box.x, Math.min(box.x + box.width, label.x)), Math.max(box.y, Math.min(box.y + box.height, label.y)));
            ctx.stroke();
          }
          ctx.fillStyle = selected ? style.currentBackground : style.background;
          ctx.fillRect(box.x, box.y, box.width, box.height);
          ctx.font = `${selected ? style.currentWeight : style.weight} ${style.size}px ${style.numberFont}`;
          ctx.fillStyle = selected ? style.currentText : style.text;
          ctx.fillText(label.text, box.x + style.paddingX, box.y + box.height / 2);
        }
        ctx.restore();
      },
    };
  }, []);
}
