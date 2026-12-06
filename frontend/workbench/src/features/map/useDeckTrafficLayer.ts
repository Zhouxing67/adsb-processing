import type { Layer } from '@deck.gl/core';
import type { PathStyleExtensionProps } from '@deck.gl/extensions';
import { PathStyleExtension } from '@deck.gl/extensions';
import { IconLayer, PathLayer, ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import type { RgbaColor } from '@/domain/palette';
import type { RouteComparisonTrajectory } from '@/state/routes/useRouteInspectionStore';
import { useMemo } from 'react';
import { buildEdgeOccupants, BULK_TRAFFIC_THRESHOLD } from './pathOverlay';
import {
  buildComparisonTrafficData,
  buildDirectedArrows,
  buildFlightTrafficData,
  buildRouteTrafficData,
  buildTrafficHighlightData,
  type ComparisonPathDatum,
  type ComparisonPointDatum,
  type DeckArrowDatum,
  type DeckObservationDotDatum,
  type DeckOriginDatum,
  type DeckPathDatum,
  type TrafficTargetRef,
} from './trafficLayerData';

export { buildDirectedArrows, BULK_TRAFFIC_THRESHOLD, type DeckArrowDatum };

const DASH_EXTENSION = new PathStyleExtension({ dash: true });

const ARROW_ICON_URL = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">' +
    '<path d="M4.2 3.2L11.8 8L4.2 12.8" fill="none" stroke="#ffffff" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round"/>' +
    '<path d="M4.2 3.2L11.8 8L4.2 12.8" fill="none" stroke="#0f172a" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>' +
  '</svg>',
)}`;

const ARROW_ICON_MAPPING = {
  arrow: { x: 0, y: 0, width: 16, height: 16, anchorX: 8, anchorY: 8, mask: false },
};

export interface TrafficDeckLayersOptions {
  flights: Map<string, MapFlightEntry>;
  routes: Map<string, MapRouteEntry>;
  comparisonTrajectories: Map<string, RouteComparisonTrajectory>;
  spreadRoutes: boolean;
  deckZoom: number;
  hoveredTarget: TrafficTargetRef | null;
  clickedTarget: TrafficTargetRef | null;
}

export interface TrafficDeckLayersResult {
  layers: Layer[];
  isBulkFlights: boolean;
  isBulkRoutes: boolean;
  originBadgeCount: number;
}

export function useDeckTrafficLayers({
  flights,
  routes,
  comparisonTrajectories,
  spreadRoutes,
  deckZoom,
  hoveredTarget,
  clickedTarget,
}: TrafficDeckLayersOptions): TrafficDeckLayersResult {
  const spreadZoom = deckZoom + 1;

  const isBulkFlights = useMemo(() => {
    let count = 0;
    for (const entry of flights.values()) {
      if (entry.trajectoryVisible || entry.pathVisible) count += 1;
      if (count > BULK_TRAFFIC_THRESHOLD) return true;
    }
    return false;
  }, [flights]);

  const isBulkRoutes = useMemo(() => {
    let count = 0;
    for (const entry of routes.values()) {
      if (entry.visible) count += 1;
      if (count > BULK_TRAFFIC_THRESHOLD) return true;
    }
    return false;
  }, [routes]);

  const flightEdgeOccupants = useMemo(
    () =>
      spreadRoutes && !isBulkFlights
        ? buildEdgeOccupants(
            [...flights.entries()]
              .filter(([, entry]) => entry.pathVisible && Boolean(entry.geometry.path))
              .sort((a, b) => a[1].slot - b[1].slot)
              .map(([id, entry]) => ({ id, path: entry.geometry.path! })),
          )
        : new Map<string, string[]>(),
    [flights, spreadRoutes, isBulkFlights],
  );

  const routeEdgeOccupants = useMemo(
    () =>
      spreadRoutes && !isBulkRoutes
        ? buildEdgeOccupants(
            [...routes.entries()]
              .filter(([, entry]) => entry.visible)
              .sort((a, b) => a[1].slot - b[1].slot)
              .map(([id, entry]) => ({ id, path: entry.geometry.path })),
          )
        : new Map<string, string[]>(),
    [routes, spreadRoutes, isBulkRoutes],
  );

  const { routeSolidData, routeDashedData, routeAllData, routeByKey, routeArrows } = useMemo(
    () => buildRouteTrafficData(routes, isBulkRoutes, spreadRoutes, routeEdgeOccupants, spreadZoom),
    [routes, isBulkRoutes, spreadRoutes, routeEdgeOccupants, spreadZoom],
  );

  const { flightPathData, flightTrajData, flightDotData, flightOriginData, flightByKey, flightArrows } = useMemo(
    () => buildFlightTrafficData(flights, isBulkFlights, spreadRoutes, flightEdgeOccupants, spreadZoom),
    [flights, isBulkFlights, spreadRoutes, flightEdgeOccupants, spreadZoom],
  );

  const { comparisonPaths, comparisonDots, comparisonOrigins } = useMemo(
    () => buildComparisonTrafficData(comparisonTrajectories),
    [comparisonTrajectories],
  );

  const { highlightData, highlightPoints } = useMemo(
    () => buildTrafficHighlightData(hoveredTarget ?? clickedTarget, routeByKey, flightByKey, flights),
    [hoveredTarget, clickedTarget, routeByKey, flightByKey, flights],
  );

  const layers = useMemo<Layer[]>(() => {
    const result: Layer[] = [];

    if (comparisonPaths.length > 0) {
      result.push(
        new PathLayer<ComparisonPathDatum, PathStyleExtensionProps<ComparisonPathDatum>>({
          id: 'traffic-comparison-trajectories',
          data: comparisonPaths,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: 2.5,
          getDashArray: [6 / 2.5, 5 / 2.5],
          dashJustified: true,
          extensions: [DASH_EXTENSION],
          widthUnits: 'pixels',
          capRounded: true,
          jointRounded: true,
          pickable: false,
        }),
      );
    }
    if (comparisonDots.length > 0) {
      result.push(
        new ScatterplotLayer<ComparisonPointDatum>({
          id: 'traffic-comparison-dots',
          data: comparisonDots,
          getPosition: d => d.position,
          getFillColor: [255, 255, 255, 245],
          getLineColor: d => d.color,
          getRadius: 3.5,
          radiusUnits: 'pixels',
          stroked: true,
          lineWidthUnits: 'pixels',
          getLineWidth: 1.5,
          pickable: false,
        }),
      );
    }
    if (comparisonOrigins.length > 0) {
      result.push(
        new ScatterplotLayer<ComparisonPointDatum>({
          id: 'traffic-comparison-origins',
          data: comparisonOrigins,
          getPosition: d => d.position,
          getFillColor: d => d.color,
          getRadius: 9,
          radiusUnits: 'pixels',
          stroked: true,
          getLineColor: [255, 255, 255, 240],
          lineWidthUnits: 'pixels',
          getLineWidth: 1.5,
          pickable: false,
        }),
        new TextLayer<ComparisonPointDatum>({
          id: 'traffic-comparison-origin-labels',
          data: comparisonOrigins,
          getPosition: d => d.position,
          getText: d => d.label ?? '',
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

    if (flightTrajData.length > 0) {
      const dashedTraj = flightTrajData.filter(d => d.dashed);
      const solidTraj = flightTrajData.filter(d => !d.dashed);
      if (solidTraj.length > 0) {
        result.push(
          new PathLayer<DeckPathDatum>({
            id: 'traffic-flight-trajectories-solid',
            data: solidTraj,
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
      if (dashedTraj.length > 0) {
        result.push(
          new PathLayer<DeckPathDatum>({
            id: 'traffic-flight-trajectories-dashed-hit',
            data: dashedTraj,
            getPath: d => d.path,
            getColor: [0, 0, 0, 1],
            getWidth: d => Math.max(d.width + 4, 8),
            widthUnits: 'pixels',
            capRounded: true,
            jointRounded: true,
            pickable: true,
          }),
          new PathLayer<DeckPathDatum, PathStyleExtensionProps<DeckPathDatum>>({
            id: 'traffic-flight-trajectories-dashed',
            data: dashedTraj,
            getPath: d => d.path,
            getColor: d => d.color,
            getWidth: d => d.width,
            getDashArray: d => [7 / d.width, 6 / d.width],
            dashJustified: true,
            extensions: [DASH_EXTENSION],
            widthUnits: 'pixels',
            widthMinPixels: 1.5,
            widthMaxPixels: 6,
            capRounded: true,
            jointRounded: true,
            pickable: true,
          }),
        );
      }
    }

    if (flightPathData.length > 0) {
      result.push(
        new PathLayer<DeckPathDatum>({
          id: 'traffic-flight-paths-halo',
          data: flightPathData,
          getPath: d => d.path,
          getColor: d => [255, 255, 255, d.haloAlpha],
          getWidth: d => d.haloWidth,
          widthUnits: 'pixels',
          widthMinPixels: 4,
          widthMaxPixels: 11,
          capRounded: true,
          jointRounded: true,
          pickable: false,
        }),
        new PathLayer<DeckPathDatum>({
          id: 'traffic-flight-paths',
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

    if (flightDotData.length > 0) {
      result.push(
        new ScatterplotLayer<DeckObservationDotDatum>({
          id: 'traffic-flight-dots',
          data: flightDotData,
          getPosition: d => d.position,
          getFillColor: [255, 255, 255, 255],
          getLineColor: d => d.color,
          getRadius: d => d.radius,
          radiusUnits: 'pixels',
          stroked: true,
          lineWidthUnits: 'pixels',
          getLineWidth: 2,
          pickable: true,
        }),
      );
    }

    if (flightArrows.length > 0) {
      result.push(
        new IconLayer<DeckArrowDatum>({
          id: 'traffic-flight-arrows',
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

    if (routeAllData.length > 0) {
      result.push(
        new PathLayer<DeckPathDatum>({
          id: 'traffic-routes-halo',
          data: routeAllData,
          getPath: d => d.path,
          getColor: d => [255, 255, 255, d.haloAlpha],
          getWidth: d => d.haloWidth,
          widthUnits: 'pixels',
          widthMinPixels: 3.5,
          widthMaxPixels: 10.5,
          capRounded: true,
          jointRounded: true,
          pickable: false,
        }),
      );
      if (routeSolidData.length > 0) {
        result.push(
          new PathLayer<DeckPathDatum>({
            id: 'traffic-routes-solid',
            data: routeSolidData,
            getPath: d => d.path,
            getColor: d => d.color,
            getWidth: d => d.width,
            widthUnits: 'pixels',
            widthMinPixels: 1.5,
            widthMaxPixels: 8,
            capRounded: true,
            jointRounded: true,
            pickable: true,
          }),
        );
      }
      if (routeDashedData.length > 0) {
        result.push(
          new PathLayer<DeckPathDatum>({
            id: 'traffic-routes-dashed-hit',
            data: routeDashedData,
            getPath: d => d.path,
            getColor: [0, 0, 0, 1],
            getWidth: d => Math.max(d.width + 4, 8),
            widthUnits: 'pixels',
            capRounded: true,
            jointRounded: true,
            pickable: true,
          }),
          new PathLayer<DeckPathDatum, PathStyleExtensionProps<DeckPathDatum>>({
            id: 'traffic-routes-dashed',
            data: routeDashedData,
            getPath: d => d.path,
            getColor: d => d.color,
            getWidth: d => d.width,
            getDashArray: d => [8 / d.width, 6 / d.width],
            dashJustified: true,
            extensions: [DASH_EXTENSION],
            widthUnits: 'pixels',
            widthMinPixels: 1.5,
            widthMaxPixels: 8,
            capRounded: true,
            jointRounded: true,
            pickable: true,
          }),
        );
      }
    }

    if (routeArrows.length > 0) {
      result.push(
        new IconLayer<DeckArrowDatum>({
          id: 'traffic-route-arrows',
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
      result.push(
        new PathLayer<DeckPathDatum>({
          id: 'traffic-highlight-halo',
          data: highlightData,
          getPath: d => d.path,
          getColor: [255, 255, 255, 245],
          getWidth: d => d.haloWidth,
          widthUnits: 'pixels',
          widthMinPixels: 6.5,
          widthMaxPixels: 13,
          capRounded: true,
          jointRounded: true,
          pickable: false,
        }),
        new PathLayer<DeckPathDatum>({
          id: 'traffic-highlight-path',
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
      result.push(
        new ScatterplotLayer<{ position: [number, number]; color: RgbaColor }>({
          id: 'traffic-highlight-points',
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

    if (flightOriginData.length > 0) {
      result.push(
        new ScatterplotLayer<DeckOriginDatum>({
          id: 'traffic-flight-origins',
          data: flightOriginData,
          getPosition: d => d.position,
          getFillColor: d => d.color,
          getRadius: 9.5,
          radiusUnits: 'pixels',
          stroked: true,
          getLineColor: [255, 255, 255, 240],
          lineWidthUnits: 'pixels',
          getLineWidth: 1.5,
          pickable: true,
        }),
        new TextLayer<DeckOriginDatum>({
          id: 'traffic-flight-origin-labels',
          data: flightOriginData,
          getPosition: d => d.position,
          getText: d => d.label,
          getColor: [255, 255, 255, 255],
          getSize: 10.5,
          sizeUnits: 'pixels',
          fontWeight: 700,
          fontFamily: 'ui-sans-serif, system-ui, sans-serif',
          getTextAnchor: 'middle',
          getAlignmentBaseline: 'center',
          pickable: false,
        }),
      );
    }

    return result;
  }, [
    comparisonPaths,
    comparisonDots,
    comparisonOrigins,
    flightTrajData,
    flightPathData,
    flightDotData,
    flightArrows,
    routeAllData,
    routeSolidData,
    routeDashedData,
    routeArrows,
    highlightData,
    highlightPoints,
    flightOriginData,
  ]);

  return {
    layers,
    isBulkFlights,
    isBulkRoutes,
    originBadgeCount: flightOriginData.length,
  };
}
