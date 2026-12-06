import type { WebMercatorViewport } from '@deck.gl/core';
import type { MutableRefObject, RefObject } from 'react';
import { useEffect } from 'react';
import type { GeoBounds } from '@/domain/geometry';
import { MAP_SELECTION_COLOR } from '@/domain/palette';

interface UseMapBoxSelectOptions {
  containerRef: RefObject<HTMLDivElement | null>;
  getViewport(): WebMercatorViewport | null;
  boxSelectHandler: MutableRefObject<((bounds: GeoBounds) => void) | undefined>;
  enabled: boolean;
  sticky: boolean;
  onDraggingChange?(dragging: boolean): void;
}

export function useMapBoxSelect({
  containerRef,
  getViewport,
  boxSelectHandler,
  enabled,
  sticky,
  onDraggingChange,
}: UseMapBoxSelectOptions) {
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    if (!enabled) {
      container.style.cursor = '';
      onDraggingChange?.(false);
      return;
    }

    container.style.cursor = sticky ? 'crosshair' : '';

    let startLocal: { x: number; y: number } | null = null;
    let startClient: { x: number; y: number } | null = null;
    let boxEl: HTMLDivElement | null = null;
    let moved = false;
    let suppressNextClick = false;

    const toLocalPoint = (event: MouseEvent): { x: number; y: number } => {
      const rect = container.getBoundingClientRect();
      return {
        x: Math.max(0, Math.min(rect.width, event.clientX - rect.left)),
        y: Math.max(0, Math.min(rect.height, event.clientY - rect.top)),
      };
    };

    const cleanupDrag = () => {
      if (boxEl) {
        boxEl.remove();
        boxEl = null;
      }
      startLocal = null;
      startClient = null;
      moved = false;
      onDraggingChange?.(false);
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };

    const updateBox = (a: { x: number; y: number }, b: { x: number; y: number }) => {
      if (!boxEl) {
        boxEl = document.createElement('div');
        Object.assign(boxEl.style, {
          position: 'absolute',
          pointerEvents: 'none',
          zIndex: '650',
          border: `2px dashed ${MAP_SELECTION_COLOR}`,
          background: `${MAP_SELECTION_COLOR}24`,
        });
        container.appendChild(boxEl);
      }
      const left = Math.min(a.x, b.x);
      const top = Math.min(a.y, b.y);
      const width = Math.abs(b.x - a.x);
      const height = Math.abs(b.y - a.y);
      boxEl.style.left = `${left}px`;
      boxEl.style.top = `${top}px`;
      boxEl.style.width = `${width}px`;
      boxEl.style.height = `${height}px`;
    };

    const onMouseMove = (event: MouseEvent) => {
      if (!startLocal || !startClient) return;
      const dist = Math.hypot(event.clientX - startClient.x, event.clientY - startClient.y);
      if (dist >= 6) moved = true;
      if (!moved) return;
      updateBox(startLocal, toLocalPoint(event));
    };

    const onMouseUp = (event: MouseEvent) => {
      if (!startLocal) return;
      const didMove = moved;
      const startPt = startLocal;
      const endPt = toLocalPoint(event);
      cleanupDrag();
      if (!didMove) return;
      const viewport = getViewport();
      if (!viewport) return;
      const [lng1, lat1] = viewport.unproject([startPt.x, startPt.y]);
      const [lng2, lat2] = viewport.unproject([endPt.x, endPt.y]);
      suppressNextClick = true;
      window.setTimeout(() => {
        suppressNextClick = false;
      }, 0);
      boxSelectHandler.current?.({
        minLng: Math.min(lng1, lng2),
        maxLng: Math.max(lng1, lng2),
        minLat: Math.min(lat1, lat2),
        maxLat: Math.max(lat1, lat2),
      });
    };

    const onMouseDown = (event: MouseEvent) => {
      if (event.button !== 0) return;
      if (!sticky && !event.shiftKey) return;
      event.preventDefault();
      event.stopPropagation();
      startLocal = toLocalPoint(event);
      startClient = { x: event.clientX, y: event.clientY };
      moved = false;
      onDraggingChange?.(true);
      window.addEventListener('mousemove', onMouseMove);
      window.addEventListener('mouseup', onMouseUp);
    };

    const onClickCapture = (event: MouseEvent) => {
      if (!suppressNextClick) return;
      event.stopPropagation();
      event.preventDefault();
      suppressNextClick = false;
    };

    container.addEventListener('mousedown', onMouseDown, true);
    container.addEventListener('click', onClickCapture, true);
    return () => {
      cleanupDrag();
      container.removeEventListener('mousedown', onMouseDown, true);
      container.removeEventListener('click', onClickCapture, true);
      container.style.cursor = '';
    };
  }, [containerRef, getViewport, boxSelectHandler, enabled, sticky, onDraggingChange]);
}
