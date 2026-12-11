import { type LabelRect } from '@/domain/mapLabelLayout';
import type { MapLabelOverlay } from './mapLabelCanvas';
import { getMapLabelStyle } from './mapLabelStyle';
import type { WebMercatorViewport } from '@deck.gl/core';
import type { WorkbenchState } from '@/api/types';
import { useCallback, useMemo, useRef } from 'react';
import { collectStandLabels, partitionAirportGraph, type StandLabelPoint } from './graphLayers';

interface UseStandLabelLayerOptions {
  state: WorkbenchState;
  visible: boolean;
  annotations?: MapLabelOverlay;
}

/**
 * Shares a DPR-matched canvas between background stands and priority annotations
 * synchronously inside deck.gl's
 * `onAfterRender` pass so text uses native OS/Skia vector rasterization (zero SDF blur)
 * while staying 100% frame-locked to the WebGL viewport during pan, zoom, and resize.
 */
export function useStandLabelRenderer({ state, visible, annotations }: UseStandLabelLayerOptions) {
  const labels = useMemo<StandLabelPoint[]>(
    () => collectStandLabels(partitionAirportGraph(state).parkingEdges, state.nodes.features),
    [state],
  );

  const annotationsRef = useRef(annotations);
  annotationsRef.current = annotations;
  const visibleRef = useRef(visible);
  const labelsRef = useRef(labels);
  visibleRef.current = visible;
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
      const scaled = stand.baseSize + (viewport.zoom + stand.zoomBias - stand.referenceZoom) * stand.zoomStep;
      const fontSize = Math.round(Math.min(stand.maxSize, Math.max(stand.minSize, scaled)) * 10) / 10;
      const margin = 48;

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.font = `${stand.weight} ${fontSize}px ${style.numberFont}`;
      ctx.textBaseline = 'middle';
      const textHeight = fontSize * style.lineHeight / style.size;
      const placed = (visibleRef.current ? items : []).flatMap(label => {
        const [x, y] = viewport.project([label.lng, label.lat]);
        if (x < -margin || x > width + margin || y < -margin || y > height + margin) return [];
        const textWidth = ctx.measureText(label.ref).width;
        const offset = label.placement === 'tip-right' ? stand.tipGap
          : label.placement === 'tip-left' ? -stand.tipGap - textWidth : -textWidth / 2;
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
        return [{ label, x, y, box, textWidth }];
      });
      ctx.save();
      const frame = annotationsRef.current?.(ctx, viewport, width, height, placed.map(item => item.box));
      ctx.restore();
      for (const { label, x, y, textWidth } of placed) {
        ctx.save();
        ctx.translate(x, y);
        if (label.angleDeg !== 0) {
          ctx.rotate((label.angleDeg * Math.PI) / 180);
        }
        let offsetX = 0;
        if (label.placement === 'tip-right') {
          ctx.textAlign = 'left';
          offsetX = stand.tipGap;
        } else if (label.placement === 'tip-left') {
          ctx.textAlign = 'right';
          offsetX = -stand.tipGap;
        } else {
          ctx.textAlign = 'center';
        }
        const left = label.placement === 'tip-left' ? offsetX - textWidth
          : label.placement === 'tip-right' ? offsetX : -textWidth / 2;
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
