import { hexToRgba, RUNWAY_INTERFACE_COLOR } from '@/domain/palette';
import type { MapLabelStyle } from './mapLabelStyle';
import type { StandLabelPoint } from './graphLayers';

export type SceneStyle = Pick<MapLabelStyle, 'uiFont' | 'numberFont' | 'badgeSize' | 'warningColor'
  | 'stand' | 'size' | 'lineHeight' | 'selectionColor'>;

// Only for headless consumers. Browser exports use the same CSS snapshot as Canvas and Deck.
export const headlessStyle: SceneStyle = {
  uiFont: '"Segoe UI", "Microsoft YaHei", system-ui, -apple-system, sans-serif',
  numberFont: '"Cascadia Mono", "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
  badgeSize: 10.5, size: 12, lineHeight: 16,
  warningColor: hexToRgba(RUNWAY_INTERFACE_COLOR, 255),
  selectionColor: [29, 95, 167, 255],
  stand: {
    minSize: 6, maxSize: 13.5, baseSize: 6, referenceZoom: 13, zoomBias: 1, zoomStep: 1.25,
    weight: 500, tipGap: 7, paddingX: 2, paddingY: 1, background: 'rgba(255,255,255,0.95)', text: '#334155',
  },
};

export function standMetrics(style: SceneStyle, zoom: number) {
  const { stand } = style;
  const scaled = stand.baseSize + (zoom + stand.zoomBias - stand.referenceZoom) * stand.zoomStep;
  const fontSize = Math.round(Math.min(stand.maxSize, Math.max(stand.minSize, scaled)) * 10) / 10;
  return { fontSize, textHeight: fontSize * style.lineHeight / style.size };
}

export function standPlacement(label: StandLabelPoint, gap: number, width: number) {
  if (label.placement === 'tip-left') return { align: 'right', x: -gap, left: -gap - width } as const;
  if (label.placement === 'tip-right') return { align: 'left', x: gap, left: gap } as const;
  return { align: 'center', x: 0, left: -width / 2 } as const;
}
