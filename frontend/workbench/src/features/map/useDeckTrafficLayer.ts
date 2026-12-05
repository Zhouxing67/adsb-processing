import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import { flattenPathCoordinates } from '@/domain/edgeGeometryIndex';
import { segmentScreenAngleDegrees } from '@/domain/geometry';
import type { RgbaColor } from '@/domain/palette';
import {
  FLIGHT_COLORS as flightColors,
  ROUTE_COLORS as routeColors,
  ROUTE_STATUS_LABELS as routeStatusLabels,
  hexToRgba,
} from '@/domain/palette';
import type { Layer } from '@deck.gl/core';
import { IconLayer, PathLayer, ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import type { Map as LeafletMap } from 'leaflet';
import type { MutableRefObject, RefObject } from 'react';
import { useEffect, useMemo, useState } from 'react';
import type { DeckPickPayload } from './deckOverlay';
import { DeckLeafletOverlay } from './deckOverlay';
import { escapeHtml } from './mapFormatting';

const ARROW_ICON_URL = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">' +
    '<path d="M4.2 3.2L11.8 8L4.2 12.8" fill="none" stroke="#ffffff" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round"/>' +
    '<path d="M4.2 3.2L11.8 8L4.2 12.8" fill="none" stroke="#0f172a" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>' +
  '</svg>',
)}`;

const ARROW_ICON_MAPPING = {
  arrow: { x: 0, y: 0, width: 16, height: 16, anchorX: 8, anchorY: 8, mask: false },
};

interface DeckPathDatum extends DeckPickPayload {
  path: Array<[number, number]>;
  color: RgbaColor;
  haloAlpha: number;
  width: number;
}

interface DeckOriginDatum extends DeckPickPayload {
  position: [number, number];
  color: RgbaColor;
  label: string;
}

export interface DeckArrowDatum {
  position: [number, number];
  angle: number;
}

interface DeckTrafficLayerOptions {
  overlayRef: RefObject<DeckLeafletOverlay | null>;
  flights: Map<string, MapFlightEntry>;
  routes: Map<string, MapRouteEntry>;
  useWebGLFlights: boolean;
  useWebGLRoutes: boolean;
  flightClickHandler: RefObject<((key: string) => void) | undefined>;
  routeClickHandler: RefObject<((key: string) => void) | undefined>;
}

function approxMeters(a: [number, number], b: [number, number]): number {
  const meanLatRad = ((a[1] + b[1]) / 2) * (Math.PI / 180);
  const dx = (b[0] - a[0]) * 111_320 * Math.max(0.1, Math.cos(meanLatRad));
  const dy = (b[1] - a[1]) * 111_320;
  return Math.hypot(dx, dy);
}

/**
 * Deduplicates direction arrows by directed segment so dense bulk overlays show clean
 * taxiway flow direction without stacking hundreds of arrows on the same edge.
 */
export function buildDirectedArrows(paths: ReadonlyArray<{ path: Array<[number, number]> }>): DeckArrowDatum[] {
  const seen = new Set<string>();
  const arrows: DeckArrowDatum[] = [];
  for (const { path } of paths) {
    if (path.length < 2) continue;
    const totalSegs = path.length - 1;
    const stride = Math.max(1, Math.ceil(totalSegs / 8));
    for (let i = 0; i < totalSegs; i += 1) {
      if (i % stride !== 0 && i !== totalSegs - 1) continue;
      const prev = path[i];
      const next = path[i + 1];
      if (approxMeters(prev, next) < 8) continue;
      const key = `${prev[0].toFixed(5)},${prev[1].toFixed(5)}->${next[0].toFixed(5)},${next[1].toFixed(5)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      arrows.push({
        position: [(prev[0] + next[0]) / 2, (prev[1] + next[1]) / 2],
        angle: -segmentScreenAngleDegrees(prev, next) || 0,
      });
    }
  }
  return arrows;
}

/**
 * Renders large route/flight collections on the GPU via deck.gl PathLayer/ScatterplotLayer/IconLayer/TextLayer,
 * preserving halos, hover/click bring-to-front highlight, directed-edge arrows, and numbered flight origins.
 */
function useDeckTrafficLayer({
  overlayRef,
  flights,
  routes,
  useWebGLFlights,
  useWebGLRoutes,
  flightClickHandler,
  routeClickHandler,
}: DeckTrafficLayerOptions) {
  const [hoveredTarget, setHoveredTarget] = useState<{ kind: 'route' | 'flight'; key: string } | null>(null);
  const [clickedTarget, setClickedTarget] = useState<{ kind: 'route' | 'flight'; key: string } | null>(null);

  const { routePathData, routeByKey, routeArrows } = useMemo(() => {
    if (!useWebGLRoutes) {
      return {
        routePathData: [] as DeckPathDatum[],
        routeByKey: new Map<string, DeckPathDatum[]>(),
        routeArrows: [] as DeckArrowDatum[],
      };
    }
    const data: DeckPathDatum[] = [];
    const byKey = new Map<string, DeckPathDatum[]>();
    for (const [routeId, entry] of routes.entries()) {
      if (!entry.visible) continue;
      const route = entry.geometry.route;
      const rejected = route.status === 'rejected';
      const verified = route.status === 'verified' || route.status === 'manual';
      const hex = routeColors[entry.slot % routeColors.length];
      const alpha = rejected ? 135 : 200;
      const haloAlpha = rejected ? 120 : 200;
      const color = hexToRgba(hex, alpha);
      const width = verified ? 3.4 : rejected ? 2.2 : 2.8;
      const tooltip = `<strong>${escapeHtml(entry.label)}</strong> · ${Math.round(route.total_length_m)} m · ${route.edge_count} 边 · ${route.flight_count ?? 0} 架次 · ${escapeHtml(routeStatusLabels[route.status] ?? route.status)}`;
      const polylines = flattenPathCoordinates(entry.geometry.path);
      const bucket: DeckPathDatum[] = [];
      for (const path of polylines) {
        const datum: DeckPathDatum = { kind: 'route', key: routeId, tooltip, path, color, haloAlpha, width };
        data.push(datum);
        bucket.push(datum);
      }
      if (bucket.length > 0) byKey.set(routeId, bucket);
    }
    return { routePathData: data, routeByKey: byKey, routeArrows: buildDirectedArrows(data) };
  }, [routes, useWebGLRoutes]);

  const { flightPathData, flightTrajData, flightOriginData, flightByKey, flightArrows } = useMemo(() => {
    if (!useWebGLFlights) {
      return {
        flightPathData: [] as DeckPathDatum[],
        flightTrajData: [] as DeckPathDatum[],
        flightOriginData: [] as DeckOriginDatum[],
        flightByKey: new Map<string, DeckPathDatum[]>(),
        flightArrows: [] as DeckArrowDatum[],
      };
    }
    const paths: DeckPathDatum[] = [];
    const trajectories: DeckPathDatum[] = [];
    const origins: DeckOriginDatum[] = [];
    const byKey = new Map<string, DeckPathDatum[]>();
    for (const [key, entry] of flights.entries()) {
      const hex = flightColors[entry.slot % flightColors.length];
      const tooltip = escapeHtml(entry.label);
      const bucket: DeckPathDatum[] = [];
      if (entry.pathVisible && entry.geometry.path) {
        const color = hexToRgba(hex, 205);
        for (const path of flattenPathCoordinates(entry.geometry.path)) {
          const datum: DeckPathDatum = { kind: 'flight', key, tooltip, path, color, haloAlpha: 200, width: 3.2 };
          paths.push(datum);
          bucket.push(datum);
        }
      }
      if (entry.trajectoryVisible) {
        const color = hexToRgba(hex, 165);
        for (const feature of entry.geometry.flight.features) {
          if (feature.geometry.type === 'LineString') {
            const coords = feature.geometry.coordinates as Array<[number, number]>;
            if (coords.length >= 2) {
              const datum: DeckPathDatum = {
                kind: 'flight',
                key,
                tooltip,
                path: coords,
                color,
                haloAlpha: 160,
                width: 2.2,
              };
              trajectories.push(datum);
              bucket.push(datum);
            }
          } else if (feature.geometry.type === 'Point') {
            const coord = feature.geometry.coordinates as [number, number];
            origins.push({
              kind: 'flight',
              key,
              tooltip,
              position: coord,
              color: hexToRgba(hex, 235),
              label: String(entry.slot + 1),
            });
            break;
          }
        }
      }
      if (bucket.length > 0) byKey.set(key, bucket);
    }
    return {
      flightPathData: paths,
      flightTrajData: trajectories,
      flightOriginData: origins,
      flightByKey: byKey,
      flightArrows: buildDirectedArrows(paths),
    };
  }, [flights, useWebGLFlights]);

  const { highlightData, highlightPoints } = useMemo(() => {
    const active = hoveredTarget ?? clickedTarget;
    if (!active) {
      return {
        highlightData: [] as DeckPathDatum[],
        highlightPoints: [] as Array<{ position: [number, number]; color: RgbaColor }>,
      };
    }
    const bucket = active.kind === 'route' ? routeByKey.get(active.key) : flightByKey.get(active.key);
    if (!bucket || bucket.length === 0) {
      return {
        highlightData: [] as DeckPathDatum[],
        highlightPoints: [] as Array<{ position: [number, number]; color: RgbaColor }>,
      };
    }
    const paths: DeckPathDatum[] = bucket.map(item => ({
      ...item,
      color: [item.color[0], item.color[1], item.color[2], 255] as RgbaColor,
      haloAlpha: 245,
      width: item.width + 1.8,
    }));
    const points: Array<{ position: [number, number]; color: RgbaColor }> = [];
    if (active.kind === 'flight') {
      const flightEntry = flights.get(active.key);
      if (flightEntry?.trajectoryVisible) {
        const line = flightEntry.geometry.flight.features.find(f => f.geometry.type === 'LineString');
        if (line && line.geometry.type === 'LineString') {
          const hex = flightColors[flightEntry.slot % flightColors.length];
          const stroke = hexToRgba(hex, 255);
          for (const coord of line.geometry.coordinates as Array<[number, number]>) {
            points.push({ position: coord, color: stroke });
          }
        }
      }
    }
    return { highlightData: paths, highlightPoints: points };
  }, [hoveredTarget, clickedTarget, routeByKey, flightByKey, flights]);

  useEffect(() => {
    const overlay = overlayRef.current;
    if (!overlay) return;
    const layers: Layer[] = [];
    if (flightTrajData.length > 0) {
      layers.push(
        new PathLayer<DeckPathDatum>({
          id: 'webgl-flight-trajectories',
          data: flightTrajData,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: d => d.width,
          widthUnits: 'pixels',
          widthMinPixels: 1.5,
          widthMaxPixels: 6,
          capRounded: true,
          jointRounded: true,
          pickable: true,
        }),
      );
    }
    if (flightPathData.length > 0) {
      layers.push(
        new PathLayer<DeckPathDatum>({
          id: 'webgl-flight-paths-halo',
          data: flightPathData,
          getPath: d => d.path,
          getColor: d => [255, 255, 255, d.haloAlpha],
          getWidth: d => d.width + 2.6,
          widthUnits: 'pixels',
          widthMinPixels: 4,
          widthMaxPixels: 10,
          capRounded: true,
          jointRounded: true,
          pickable: false,
        }),
        new PathLayer<DeckPathDatum>({
          id: 'webgl-flight-paths',
          data: flightPathData,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: d => d.width,
          widthUnits: 'pixels',
          widthMinPixels: 2,
          widthMaxPixels: 8,
          capRounded: true,
          jointRounded: true,
          pickable: true,
        }),
      );
    }
    if (flightArrows.length > 0) {
      layers.push(
        new IconLayer<DeckArrowDatum>({
          id: 'webgl-flight-arrows',
          data: flightArrows,
          iconAtlas: ARROW_ICON_URL,
          iconMapping: ARROW_ICON_MAPPING,
          getIcon: () => 'arrow',
          getPosition: d => d.position,
          getAngle: d => d.angle,
          getSize: 12,
          sizeUnits: 'pixels',
          pickable: false,
        }),
      );
    }
    if (flightOriginData.length > 0) {
      layers.push(
        new ScatterplotLayer<DeckOriginDatum>({
          id: 'webgl-flight-origins',
          data: flightOriginData,
          getPosition: d => d.position,
          getFillColor: d => d.color,
          getRadius: 8.5,
          radiusUnits: 'pixels',
          stroked: true,
          getLineColor: [255, 255, 255, 235],
          lineWidthUnits: 'pixels',
          getLineWidth: 1.5,
          pickable: true,
        }),
        new TextLayer<DeckOriginDatum>({
          id: 'webgl-flight-origin-labels',
          data: flightOriginData,
          getPosition: d => d.position,
          getText: d => d.label,
          getColor: [255, 255, 255, 255],
          getSize: 10,
          sizeUnits: 'pixels',
          fontWeight: 700,
          fontFamily: 'ui-sans-serif, system-ui, sans-serif',
          getTextAnchor: 'middle',
          getAlignmentBaseline: 'center',
          pickable: false,
        }),
      );
    }
    if (routePathData.length > 0) {
      layers.push(
        new PathLayer<DeckPathDatum>({
          id: 'webgl-routes-halo',
          data: routePathData,
          getPath: d => d.path,
          getColor: d => [255, 255, 255, d.haloAlpha],
          getWidth: d => d.width + 2.6,
          widthUnits: 'pixels',
          widthMinPixels: 3.5,
          widthMaxPixels: 9.5,
          capRounded: true,
          jointRounded: true,
          pickable: false,
        }),
        new PathLayer<DeckPathDatum>({
          id: 'webgl-routes',
          data: routePathData,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: d => d.width,
          widthUnits: 'pixels',
          widthMinPixels: 1.5,
          widthMaxPixels: 7,
          capRounded: true,
          jointRounded: true,
          pickable: true,
        }),
      );
    }
    if (routeArrows.length > 0) {
      layers.push(
        new IconLayer<DeckArrowDatum>({
          id: 'webgl-route-arrows',
          data: routeArrows,
          iconAtlas: ARROW_ICON_URL,
          iconMapping: ARROW_ICON_MAPPING,
          getIcon: () => 'arrow',
          getPosition: d => d.position,
          getAngle: d => d.angle,
          getSize: 12,
          sizeUnits: 'pixels',
          pickable: false,
        }),
      );
    }
    if (highlightData.length > 0) {
      layers.push(
        new PathLayer<DeckPathDatum>({
          id: 'webgl-highlight-halo',
          data: highlightData,
          getPath: d => d.path,
          getColor: [255, 255, 255, 245],
          getWidth: d => d.width + 4.2,
          widthUnits: 'pixels',
          widthMinPixels: 6.5,
          widthMaxPixels: 13,
          capRounded: true,
          jointRounded: true,
          pickable: false,
        }),
        new PathLayer<DeckPathDatum>({
          id: 'webgl-highlight-path',
          data: highlightData,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: d => d.width,
          widthUnits: 'pixels',
          widthMinPixels: 3.5,
          widthMaxPixels: 9.5,
          capRounded: true,
          jointRounded: true,
          pickable: false,
        }),
      );
    }
    if (highlightPoints.length > 0) {
      layers.push(
        new ScatterplotLayer<{ position: [number, number]; color: RgbaColor }>({
          id: 'webgl-highlight-points',
          data: highlightPoints,
          getPosition: d => d.position,
          getFillColor: [255, 255, 255, 255],
          getLineColor: d => d.color,
          getRadius: 4,
          radiusUnits: 'pixels',
          stroked: true,
          lineWidthUnits: 'pixels',
          getLineWidth: 2,
          pickable: false,
        }),
      );
    }
    overlay.setLayers(
      layers,
      payload => {
        setClickedTarget({ kind: payload.kind, key: payload.key });
        if (payload.kind === 'route') routeClickHandler.current?.(payload.key);
        else flightClickHandler.current?.(payload.key);
      },
      payload => {
        setHoveredTarget(payload ? { kind: payload.kind, key: payload.key } : null);
      },
    );
  }, [
    overlayRef,
    routePathData,
    routeArrows,
    flightPathData,
    flightTrajData,
    flightOriginData,
    flightArrows,
    highlightData,
    highlightPoints,
    flightClickHandler,
    routeClickHandler,
  ]);
}

interface DeckTrafficProps extends DeckTrafficLayerOptions {
  mapRef: RefObject<LeafletMap>;
  overlayRef: MutableRefObject<DeckLeafletOverlay | null>;
  onReadyChange(ready: boolean): void;
}

export function DeckTraffic({ mapRef, onReadyChange, ...options }: DeckTrafficProps) {
  const { overlayRef } = options;
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const overlay = new DeckLeafletOverlay(map, onReadyChange);
    overlayRef.current = overlay;
    return () => {
      if (overlayRef.current !== overlay) return;
      overlay.destroy();
      overlayRef.current = null;
      onReadyChange(false);
    };
  }, [mapRef, onReadyChange, overlayRef]);
  useDeckTrafficLayer(options);
  return null;
}
