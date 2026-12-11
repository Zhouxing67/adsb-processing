import type { RgbaColor } from '@/domain/palette';

/** Marker geometry is shared by picking layers and label clearance calculations. */
export const OBSERVATION_POINT_STYLE = {
  normal: { radius: 4, strokeWidth: 2 },
  current: { radius: 8, strokeWidth: 3 },
} as const;

/** Canvas and Deck labels consume the same resolved CSS tokens. */
export interface MapLabelStyle {
  uiFont: string; numberFont: string; size: number; lineHeight: number;
  weight: number; currentWeight: number; paddingX: number; paddingY: number;
  gap: number; pointGap: number; text: string; background: string;
  currentText: string; currentBackground: string; badgeSize: number;
  selectionColor: RgbaColor; warningColor: RgbaColor;
  stand: { minSize: number; maxSize: number; baseSize: number; referenceZoom: number;
    zoomBias: number; zoomStep: number; weight: number; tipGap: number;
    paddingX: number; paddingY: number; background: string; text: string };
}
let cached: { signature: string; style: MapLabelStyle } | undefined;
export function getMapLabelStyle(): MapLabelStyle {
  const root = document.documentElement;
  const signature = `${root.className}|${root.getAttribute('style') ?? ''}`;
  if (cached?.signature === signature) return cached.style;
  const css = getComputedStyle(root);
  const value = (name: string) => css.getPropertyValue(name).trim();
  const number = (name: string) => Number.parseFloat(value(name));
  // Canvas resolves CSS color syntax for WebGL without a second semantic palette.
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const context = canvas.getContext('2d')!;
  const rgba = (name: string): RgbaColor => {
    context.clearRect(0, 0, 1, 1);
    context.fillStyle = value(name);
    context.fillRect(0, 0, 1, 1);
    const [red, green, blue, alpha] = context.getImageData(0, 0, 1, 1).data;
    return [red, green, blue, alpha];
  };
  const style: MapLabelStyle = {
    uiFont: value('--font-family-ui'), numberFont: value('--font-family-mono'),
    size: number('--map-number-size'), lineHeight: number('--map-number-line-height'),
    weight: number('--map-number-weight'), currentWeight: number('--map-number-current-weight'),
    paddingX: number('--map-number-padding-x'), paddingY: number('--map-number-padding-y'),
    gap: number('--map-number-gap'), pointGap: number('--map-number-point-gap'),
    text: value('--map-number-text'), background: value('--map-number-background'),
    currentText: value('--map-number-current-text'), currentBackground: value('--map-number-current-background'),
    badgeSize: number('--map-badge-size'),
    selectionColor: rgba('--state-current-color'), warningColor: rgba('--accent-amber'),
    stand: { minSize: number('--map-stand-min-size'), maxSize: number('--map-stand-max-size'),
      baseSize: number('--map-stand-base-size'), referenceZoom: number('--map-stand-reference-zoom'),
      zoomBias: number('--map-stand-zoom-bias'), zoomStep: number('--map-stand-zoom-step'),
      weight: number('--map-stand-weight'), tipGap: number('--map-stand-tip-gap'),
      paddingX: number('--map-stand-padding-x'), paddingY: number('--map-stand-padding-y'),
      background: value('--map-stand-background'),
      text: value('--map-stand-text') },
  };
  cached = { signature, style };
  return style;
}

const listeners = new Set<() => void>();
let pendingFrame: number | undefined;
/** Also call after direct CSSOM edits (insertRule / replaceSync). */
export function invalidateMapLabelStyle() {
  cached = undefined;
  if (listeners.size && pendingFrame === undefined) {
    pendingFrame = requestAnimationFrame(() => {
      pendingFrame = undefined;
      for (const listener of listeners) listener();
    });
  }
}
let stopObserving: (() => void) | undefined;
export function subscribeMapLabelStyle(listener: () => void) {
  listeners.add(listener);
  if (!stopObserving) {
    const rootObserver = new MutationObserver(invalidateMapLabelStyle);
    rootObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style'] });
    const isStylesheet = (node: Node) => node instanceof Element
      && (node.matches('style, link[rel="stylesheet"]') || !!node.querySelector('style, link[rel="stylesheet"]'));
    const headObserver = new MutationObserver(records => {
      const changed = records.some(record => {
        const target = record.target instanceof Element ? record.target : record.target.parentElement;
        // Include rel changes away from stylesheet, which also change the cascade.
        if (target?.matches('style, link')) return true;
        return [...Array.from(record.addedNodes), ...Array.from(record.removedNodes)].some(isStylesheet);
      });
      if (changed) invalidateMapLabelStyle();
    });
    headObserver.observe(document.head, { subtree: true, childList: true, characterData: true,
      attributes: true, attributeFilter: ['href', 'rel', 'media', 'disabled'] });
    const onLoad = (event: Event) => { if (event.target instanceof HTMLLinkElement && event.target.rel === 'stylesheet') invalidateMapLabelStyle(); };
    const media = matchMedia('(prefers-color-scheme: dark)');
    document.head.addEventListener('load', onLoad, true);
    document.fonts.addEventListener('loadingdone', invalidateMapLabelStyle);
    media.addEventListener('change', invalidateMapLabelStyle);
    window.addEventListener('workbench:theme-change', invalidateMapLabelStyle);
    // Styles may have changed while no map was mounted.
    cached = undefined;
    stopObserving = () => {
      rootObserver.disconnect(); headObserver.disconnect();
      document.head.removeEventListener('load', onLoad, true);
      document.fonts.removeEventListener('loadingdone', invalidateMapLabelStyle);
      media.removeEventListener('change', invalidateMapLabelStyle);
      window.removeEventListener('workbench:theme-change', invalidateMapLabelStyle);
      if (pendingFrame !== undefined) cancelAnimationFrame(pendingFrame);
      pendingFrame = undefined;
    };
  }
  return () => {
    listeners.delete(listener);
    if (!listeners.size) { stopObserving?.(); stopObserving = undefined; }
  };
}
