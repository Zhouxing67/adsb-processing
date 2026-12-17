import { type LabelRect } from '@/domain/mapLabelLayout';
import type { MapLabelOverlay } from './mapLabelCanvas';
import { getMapLabelStyle } from './mapLabelStyle';
import type { WebMercatorViewport } from '@deck.gl/core';
import { useCallback, useRef } from 'react';
import type { StandLabelPoint } from './graphLayers';
import { standMetrics, standPlacement } from './sceneStyle';

interface UseStandLabelLayerOptions {
  labels: StandLabelPoint[];
  annotations?: MapLabelOverlay;
}

/**
 * Shares a DPR-matched canvas between background stands and priority annotations
 * synchronously inside deck.gl's
 * `onAfterRender` pass so text uses native OS/Skia vector rasterization (zero SDF blur)
 * while staying 100% frame-locked to the WebGL viewport during pan, zoom, and resize.
 */
export function useStandLabelRenderer({ labels, annotations }: UseStandLabelLayerOptions) {
  const annotationsRef = useRef(annotations);
  annotationsRef.current = annotations;
  const labelsRef = useRef(labels);
  labelsRef.current = labels;

  return useCallback(
    (canvas: HTMLCanvasElement | null, viewport: WebMercatorViewport | null, width: number, height: number) => {
      if (!canvas) return;
      const dpr = Math.max(1, window.devicePixelRatio || 1);
      const targetW = Math.max(1, Math.round(width * dpr));
      const targetH = Math.max(1, Math.round(height * dpr));
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
        canvas.style.width = `${width}px`;
        canvas.style.height = `${height}px`;
      }
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, targetW, targetH);

      const items = labelsRef.current;
      if (!viewport || width <= 0 || height <= 0) {
        return;
      }

      const style = getMapLabelStyle();
      const stand = style.stand;
      const { fontSize, textHeight } = standMetrics(style, viewport.zoom);
      const margin = 48;

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.font = `${stand.weight} ${fontSize}px ${style.numberFont}`;
      ctx.textBaseline = 'middle';
      const placed = items.flatMap(label => {
        const [x, y] = viewport.project([label.lng, label.lat]);
        if (x < -margin || x > width + margin || y < -margin || y > height + margin) return [];
        const textWidth = ctx.measureText(label.ref).width;
        const placement = standPlacement(label, stand.tipGap, textWidth);
        const offset = placement.left;
        const radians = label.angleDeg * Math.PI / 180;
        const leftX = offset - stand.paddingX;
        const rightX = offset + textWidth + stand.paddingX;
        const halfHeight = textHeight / 2 + stand.paddingY;
        const corners = [[leftX, -halfHeight], [rightX, -halfHeight],
          [leftX, halfHeight], [rightX, halfHeight]]
          .map(([dx, dy]) => [x + dx * Math.cos(radians) - dy * Math.sin(radians), y + dx * Math.sin(radians) + dy * Math.cos(radians)]);
        const left = Math.min(...corners.map(point => point[0]));
        const top = Math.min(...corners.map(point => point[1]));
        const box: LabelRect = { x: left, y: top, width: Math.max(...corners.map(point => point[0])) - left,
          height: Math.max(...corners.map(point => point[1])) - top };
        return [{ label, x, y, box, textWidth, placement }];
      });
      ctx.save();
      const frame = annotationsRef.current?.(ctx, viewport, width, height, placed.map(item => item.box));
      ctx.restore();
      for (const { label, x, y, textWidth, placement } of placed) {
        ctx.save();
        ctx.translate(x, y);
        if (label.angleDeg !== 0) {
          ctx.rotate((label.angleDeg * Math.PI) / 180);
        }
        const { x: offsetX, left, align } = placement;
        ctx.textAlign = align;
        ctx.fillStyle = stand.background;
        ctx.fillRect(left - stand.paddingX, -textHeight / 2 - stand.paddingY,
          textWidth + 2 * stand.paddingX, textHeight + 2 * stand.paddingY);
        ctx.fillStyle = stand.text;
        ctx.fillText(label.ref, offsetX, 0);
        ctx.restore();
      }
      frame?.draw();
    },
    [],
  );
}
