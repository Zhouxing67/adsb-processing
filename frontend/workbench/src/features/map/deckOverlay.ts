import type { Layer, PickingInfo } from '@deck.gl/core';
import { Deck, MapView as DeckMapView } from '@deck.gl/core';
import type { LeafletMouseEvent, Map as LeafletMap } from 'leaflet';

export interface DeckPickPayload {
  kind: 'route' | 'flight';
  key: string;
  tooltip?: string;
}

/**
 * Lightweight, pointer-transparent WebGL overlay synchronizing a deck.gl `Deck`
 * instance with a Leaflet 1.9 map viewport (including fractional `zoomSnap`).
 */
export class DeckLeafletOverlay {
  private readonly map: LeafletMap;
  private readonly container: HTMLDivElement;
  private readonly canvas: HTMLCanvasElement;
  private readonly tooltipEl: HTMLDivElement;
  private deck: Deck<DeckMapView> | null = null;
  private webglFailed = false;
  private layers: Layer[] = [];
  private hoverFrame = 0;
  private pendingHoverPoint: { x: number; y: number } | null = null;
  private lastHoverId: string | null = null;
  private onPickClick: ((payload: DeckPickPayload) => void) | null = null;
  private onPickHover: ((payload: DeckPickPayload | null) => void) | null = null;
  private readonly onReadyChange: ((ready: boolean) => void) | null;

  constructor(map: LeafletMap, onReadyChange?: (ready: boolean) => void) {
    this.map = map;
    this.onReadyChange = onReadyChange ?? null;
    this.container = document.createElement('div');
    this.container.className = 'deck-webgl-overlay';
    Object.assign(this.container.style, {
      position: 'absolute',
      inset: '0',
      pointerEvents: 'none',
      zIndex: '455',
      overflow: 'hidden',
    });

    this.canvas = document.createElement('canvas');
    Object.assign(this.canvas.style, {
      width: '100%',
      height: '100%',
      display: 'block',
      pointerEvents: 'none',
    });
    this.container.appendChild(this.canvas);

    this.tooltipEl = document.createElement('div');
    this.tooltipEl.className = 'leaflet-tooltip leaflet-tooltip-top';
    Object.assign(this.tooltipEl.style, {
      position: 'absolute',
      pointerEvents: 'none',
      display: 'none',
      zIndex: '660',
      transform: 'translate(-50%, calc(-100% - 10px))',
      whiteSpace: 'nowrap',
    });
    this.container.appendChild(this.tooltipEl);

    this.map.getContainer().appendChild(this.container);

    this.map.on('move', this.syncView);
    this.map.on('zoom', this.syncView);
    this.map.on('viewreset', this.syncView);
    this.map.on('resize', this.syncView);
    this.map.on('mousemove', this.handleMouseMove);
    this.map.on('mouseout', this.hideTooltip);
  }

  private ensureDeck(): Deck<DeckMapView> | null {
    if (this.deck) return this.deck;
    if (this.webglFailed) return null;
    const size = this.map.getSize();
    if (size.x <= 0 || size.y <= 0) return null;
    try {
      this.deck = new Deck({
        canvas: this.canvas,
        width: size.x,
        height: size.y,
        views: new DeckMapView({ repeat: false }),
        initialViewState: this.computeViewState(),
        controller: false,
        useDevicePixels: true,
        layers: this.layers,
      });
    } catch {
      // Headless or restricted environments without WebGL gracefully degrade to Leaflet.
      this.webglFailed = true;
      this.onReadyChange?.(false);
      return null;
    }
    this.onReadyChange?.(true);
    return this.deck;
  }

  private computeViewState() {
    const center = this.map.getCenter();
    return {
      longitude: center.lng,
      latitude: center.lat,
      zoom: Math.max(0, this.map.getZoom() - 1),
      pitch: 0,
      bearing: 0,
    };
  }

  private readonly syncView = () => {
    if (this.layers.length === 0) return;
    const size = this.map.getSize();
    if (size.x <= 0 || size.y <= 0) return;
    const deck = this.deck ?? this.ensureDeck();
    if (!deck) return;
    this.container.style.display = 'block';
    deck.setProps({
      width: size.x,
      height: size.y,
      viewState: this.computeViewState(),
      layers: this.layers,
    });
  };

  setLayers(
    layers: Layer[],
    onPickClick: ((payload: DeckPickPayload) => void) | null,
    onPickHover?: ((payload: DeckPickPayload | null) => void) | null,
  ) {
    this.layers = layers;
    this.onPickClick = onPickClick;
    this.onPickHover = onPickHover ?? null;
    if (layers.length === 0) {
      this.hideTooltip();
      this.container.style.display = 'none';
      if (this.deck) {
        this.deck.setProps({ layers: [] });
      }
      return;
    }
    this.container.style.display = 'block';
    const deck = this.ensureDeck();
    if (!deck) return;
    const size = this.map.getSize();
    deck.setProps({
      width: size.x,
      height: size.y,
      viewState: this.computeViewState(),
      layers,
    });
  }

  private pickAt(x: number, y: number): PickingInfo | null {
    if (!this.deck || this.layers.length === 0) return null;
    try {
      const info = this.deck.pickObject({ x, y, radius: 6 });
      return info?.object ? info : null;
    } catch {
      return null;
    }
  }

  /** Returns true when a WebGL traffic feature consumed the click. */
  handleMapClick(event: LeafletMouseEvent): boolean {
    if (!this.onPickClick || this.layers.length === 0) return false;
    const info = this.pickAt(event.containerPoint.x, event.containerPoint.y);
    const payload = info?.object as DeckPickPayload | undefined;
    if (!payload) return false;
    this.onPickClick(payload);
    return true;
  }

  private readonly handleMouseMove = (event: LeafletMouseEvent) => {
    if (this.layers.length === 0 || !this.deck) return;
    this.pendingHoverPoint = { x: event.containerPoint.x, y: event.containerPoint.y };
    if (this.hoverFrame) return;
    this.hoverFrame = window.requestAnimationFrame(() => {
      this.hoverFrame = 0;
      const point = this.pendingHoverPoint;
      this.pendingHoverPoint = null;
      if (!point) return;
      const info = this.pickAt(point.x, point.y);
      const payload = info?.object as DeckPickPayload | undefined;
      const nextHoverId = payload ? `${payload.kind}:${payload.key}` : null;
      if (nextHoverId !== this.lastHoverId) {
        this.lastHoverId = nextHoverId;
        this.onPickHover?.(payload ?? null);
      }
      if (payload?.tooltip) {
        this.tooltipEl.innerHTML = payload.tooltip;
        this.tooltipEl.style.left = `${point.x}px`;
        this.tooltipEl.style.top = `${point.y}px`;
        this.tooltipEl.style.display = 'block';
      } else {
        this.tooltipEl.style.display = 'none';
      }
    });
  };

  private readonly hideTooltip = () => {
    this.tooltipEl.style.display = 'none';
    if (this.lastHoverId !== null) {
      this.lastHoverId = null;
      this.onPickHover?.(null);
    }
  };

  destroy() {
    window.cancelAnimationFrame(this.hoverFrame);
    this.hoverFrame = 0;
    this.map.off('move', this.syncView);
    this.map.off('zoom', this.syncView);
    this.map.off('viewreset', this.syncView);
    this.map.off('resize', this.syncView);
    this.map.off('mousemove', this.handleMouseMove);
    this.map.off('mouseout', this.hideTooltip);
    if (this.deck) {
      this.deck.finalize();
      this.deck = null;
    }
    this.container.remove();
  }
}
