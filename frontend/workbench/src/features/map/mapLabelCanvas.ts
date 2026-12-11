import type { WebMercatorViewport } from '@deck.gl/core';
import type { LabelRect } from '@/domain/mapLabelLayout';

export interface MapLabelFrame { protectedRects: LabelRect[]; draw(): void }
export type MapLabelOverlay = (context: CanvasRenderingContext2D, viewport: WebMercatorViewport,
  width: number, height: number, backgroundLabels: LabelRect[]) => MapLabelFrame;
