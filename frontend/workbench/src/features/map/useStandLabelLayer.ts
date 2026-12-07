import type { WebMercatorViewport } from '@deck.gl/core';
import type { WorkbenchState } from '@/api/types';
import { useCallback, useMemo, useRef } from 'react';
import { collectStandLabels, partitionAirportGraph, type StandLabelPoint } from './graphLayers';

interface UseStandLabelLayerOptions {
  state: WorkbenchState;
  visible: boolean;
}

const STAND_TIP_GAP_PX = 7;

function resolveStandLabelFontSize(mapZoom: number): number {
  const scaled = 6 + (mapZoom - 13) * 1.25;
  return Math.round(Math.min(13.5, Math.max(6, scaled)) * 10) / 10;
}

/**
 * Renders stand labels on a DPR-matched 2D canvas synchronously inside deck.gl's
 * `onAfterRender` pass so text uses native OS/Skia vector rasterization (zero SDF blur)
 * while staying 100% frame-locked to the WebGL viewport during pan, zoom, and resize.
 */
export function useStandLabelRenderer({ state, visible }: UseStandLabelLayerOptions) {
  const labels = useMemo<StandLabelPoint[]>(
    () => collectStandLabels(partitionAirportGraph(state).parkingEdges, state.nodes.features),
    [state],
  );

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
      if (!visibleRef.current || !viewport || items.length === 0 || width <= 0 || height <= 0) {
        return;
      }

      const fontSize = resolveStandLabelFontSize(viewport.zoom + 1);
      const margin = 48;

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.font = `600 ${fontSize}px "Segoe UI", "Microsoft YaHei", system-ui, -apple-system, sans-serif`;
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.lineWidth = 2.6;
      ctx.strokeStyle = 'rgba(248, 250, 252, 0.92)';
      ctx.fillStyle = '#334155';

      for (let i = 0; i < items.length; i += 1) {
        const label = items[i];
        const [x, y] = viewport.project([label.lng, label.lat]);
        if (x < -margin || x > width + margin || y < -margin || y > height + margin) continue;

        ctx.save();
        ctx.translate(x, y);
        if (label.angleDeg !== 0) {
          ctx.rotate((label.angleDeg * Math.PI) / 180);
        }
        let offsetX = 0;
        if (label.placement === 'tip-right') {
          ctx.textAlign = 'left';
          offsetX = STAND_TIP_GAP_PX;
        } else if (label.placement === 'tip-left') {
          ctx.textAlign = 'right';
          offsetX = -STAND_TIP_GAP_PX;
        } else {
          ctx.textAlign = 'center';
        }
        ctx.strokeText(label.ref, offsetX, 0);
        ctx.fillText(label.ref, offsetX, 0);
        ctx.restore();
      }
    },
    [],
  );
}
