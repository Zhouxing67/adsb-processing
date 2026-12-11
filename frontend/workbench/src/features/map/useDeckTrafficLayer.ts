import { useMapLabelStyle } from './useMapLabelStyle';
import { useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import type { Layer } from '@deck.gl/core';
import type { PathStyleExtensionProps } from '@deck.gl/extensions';
import { PathStyleExtension } from '@deck.gl/extensions';
import { IconLayer, PathLayer, ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import type { RgbaColor } from '@/domain/palette';
import type { RouteComparisonTrajectory } from '@/api/types';
import { useMemo } from 'react';
import { buildEdgeOccupants, BULK_TRAFFIC_THRESHOLD, FLOW_CORRIDOR_THRESHOLD } from './pathOverlay';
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
  '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">' +
    '<path d="M5.5 4.8L19.2 12L5.5 19.2L9.2 12Z" fill="#ffffff"/>' +
  '</svg>',
)}`;

const ARROW_ICON_MAPPING = {
  arrow: { x: 0, y: 0, width: 24, height: 24, anchorX: 12, anchorY: 12, mask: true },
};

function buildArrowIconLayers(
  idPrefix: string,
  data: DeckArrowDatum[],
  sizePx: number,
  withHalo = true,
): Layer[] {
  if (data.length === 0) return [];
  const layers: Layer[] = [];
  if (withHalo) {
    layers.push(
      new IconLayer<DeckArrowDatum>({
        id: `${idPrefix}-halo`,
        data,
        iconAtlas: ARROW_ICON_URL,
        iconMapping: ARROW_ICON_MAPPING,
        getIcon: () => 'arrow',
        getPosition: d => d.position,
        getAngle: d => d.angle,
        getColor: [255, 255, 255, 235],
        getSize: sizePx + 3.5,
        sizeUnits: 'pixels',
        pickable: false,
      }),
    );
  }
  layers.push(
    new IconLayer<DeckArrowDatum>({
      id: idPrefix,
      data,
      iconAtlas: ARROW_ICON_URL,
      iconMapping: ARROW_ICON_MAPPING,
      getIcon: () => 'arrow',
      getPosition: d => d.position,
      getAngle: d => d.angle,
      getColor: d => d.color ?? [29, 95, 167, 245],
      getSize: sizePx,
      sizeUnits: 'pixels',
      pickable: false,
    }),
  );
  return layers;
}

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
  const labelStyle = useMapLabelStyle();
  const spreadZoom = deckZoom + 1;

  const { visibleFlightPathCount, isBulkFlights } = useMemo(() => {
    let visibleCount = 0;
    let pathCount = 0;
    for (const entry of flights.values()) {
      if (entry.trajectoryVisible || entry.pathVisible) visibleCount += 1;
      if (entry.pathVisible && entry.geometry.path) pathCount += 1;
    }
    return { visibleFlightPathCount: pathCount, isBulkFlights: visibleCount > BULK_TRAFFIC_THRESHOLD };
  }, [flights]);

  const { visibleRouteCount, isBulkRoutes } = useMemo(() => {
    let count = 0;
    for (const entry of routes.values()) {
      if (entry.visible) count += 1;
    }
    return { visibleRouteCount: count, isBulkRoutes: count > BULK_TRAFFIC_THRESHOLD };
  }, [routes]);

  const useFlightCorridor = spreadRoutes && visibleFlightPathCount >= FLOW_CORRIDOR_THRESHOLD;
  const useRouteCorridor = spreadRoutes && visibleRouteCount >= FLOW_CORRIDOR_THRESHOLD;

  const flightEdgeOccupants = useMemo(
    () =>
      spreadRoutes && !useFlightCorridor && !isBulkFlights
        ? buildEdgeOccupants(
            [...flights.entries()]
              .filter(([, entry]) => entry.pathVisible && Boolean(entry.geometry.path))
              .sort((a, b) => a[1].slot - b[1].slot)
              .map(([id, entry]) => ({ id, path: entry.geometry.path! })),
          )
        : new Map<string, string[]>(),
    [flights, spreadRoutes, useFlightCorridor, isBulkFlights],
  );

  const routeEdgeOccupants = useMemo(
    () =>
      spreadRoutes && !useRouteCorridor && !isBulkRoutes
        ? buildEdgeOccupants(
            [...routes.entries()]
              .filter(([, entry]) => entry.visible)
              .sort((a, b) => a[1].slot - b[1].slot)
              .map(([id, entry]) => ({ id, path: entry.geometry.path })),
          )
        : new Map<string, string[]>(),
    [routes, spreadRoutes, useRouteCorridor, isBulkRoutes],
  );

  const { routeSolidData, routeDashedData, routeAllData, routeByKey, routeArrows } = useMemo(
    () =>
      buildRouteTrafficData(
        routes,
        isBulkRoutes,
        spreadRoutes,
        useRouteCorridor,
        routeEdgeOccupants,
        spreadZoom,
      ),
    [routes, isBulkRoutes, spreadRoutes, useRouteCorridor, routeEdgeOccupants, spreadZoom],
  );

  const { flightPathData, flightTrajData, flightDotData, flightOriginData, flightByKey, flightArrows } = useMemo(
    () =>
      buildFlightTrafficData(
        flights,
        isBulkFlights,
        spreadRoutes,
        useFlightCorridor,
        flightEdgeOccupants,
        spreadZoom,
      ),
    [flights, isBulkFlights, spreadRoutes, useFlightCorridor, flightEdgeOccupants, spreadZoom],
  );

  const selectedComparisonKey = useRouteInspectionStore(store => store.selectedComparisonKey);
  const { comparisonPaths, comparisonDots, comparisonOrigins } = useMemo(
    () => {
      const data = buildComparisonTrafficData(comparisonTrajectories);
      const activeKey = hoveredTarget?.kind === 'flight' && comparisonTrajectories.has(hoveredTarget.key)
        ? hoveredTarget.key : selectedComparisonKey && comparisonTrajectories.has(selectedComparisonKey) ? selectedComparisonKey : null;
      const emphasize = <T extends ComparisonPathDatum | ComparisonPointDatum>(items: T[]): T[] => items
        .map(item => activeKey && item.key !== activeKey
          ? { ...item, color: [...item.color.slice(0, 3), 55] as RgbaColor } : item)
        .sort((a, b) => Number(a.key === activeKey) - Number(b.key === activeKey));
      return { comparisonPaths: emphasize(data.comparisonPaths), comparisonDots: emphasize(data.comparisonDots), comparisonOrigins: emphasize(data.comparisonOrigins) };
    },
    [comparisonTrajectories, selectedComparisonKey, hoveredTarget],
  );

  const { highlightData, highlightPoints, highlightArrows } = useMemo(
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
          getWidth: d => selectedComparisonKey === d.key ? 4 : 2.5,
          updateTriggers: { getColor: [selectedComparisonKey], getWidth: [selectedComparisonKey] },
          getDashArray: [6 / 2.5, 5 / 2.5],
          dashJustified: true,
          extensions: [DASH_EXTENSION],
          widthUnits: 'pixels',
          capRounded: true,
          jointRounded: true,
          pickable: true,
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
          pickable: true,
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
          pickable: true,
        }),
        new TextLayer<ComparisonPointDatum>({
          id: 'traffic-comparison-origin-labels',
          data: comparisonOrigins,
          getPosition: d => d.position,
          getText: d => d.label ?? '',
          getColor: [255, 255, 255, 255],
          getSize: labelStyle.badgeSize,
          sizeUnits: 'pixels',
          fontWeight: 700,
          fontFamily: labelStyle.uiFont,
          getTextAnchor: 'middle',
          getAlignmentBaseline: 'center',
          pickable: true,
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
      const dimFlightContext = useFlightCorridor && highlightData.length > 0;
      if (!useFlightCorridor) {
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
        );
      }
      result.push(
        new PathLayer<DeckPathDatum>({
          id: 'traffic-flight-paths',
          data: flightPathData,
          opacity: dimFlightContext ? 0.28 : 1,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: d => d.width,
          widthUnits: 'pixels',
          widthMinPixels: useFlightCorridor ? 1.5 : 2,
          widthMaxPixels: useFlightCorridor ? 4 : 8,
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

    result.push(
      ...buildArrowIconLayers(
        'traffic-flight-arrows',
        flightArrows,
        useFlightCorridor ? 7.5 : 10,
        !useFlightCorridor,
      ),
    );

    if (routeAllData.length > 0) {
      const dimRouteContext = useRouteCorridor && highlightData.length > 0;
      if (!useRouteCorridor) {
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
      }
      if (routeSolidData.length > 0) {
        result.push(
          new PathLayer<DeckPathDatum>({
            id: 'traffic-routes-solid',
            data: routeSolidData,
            opacity: dimRouteContext ? 0.28 : 1,
            getPath: d => d.path,
            getColor: d => d.color,
            getWidth: d => d.width,
            widthUnits: 'pixels',
            widthMinPixels: 1.5,
            widthMaxPixels: useRouteCorridor ? 4 : 8,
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

    result.push(
      ...buildArrowIconLayers(
        'traffic-route-arrows',
        routeArrows,
        useRouteCorridor ? 7.5 : 10,
        !useRouteCorridor,
      ),
    );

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

    result.push(...buildArrowIconLayers('traffic-highlight-arrows', highlightArrows, 11.5));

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
          getSize: labelStyle.badgeSize,
          sizeUnits: 'pixels',
          fontWeight: 700,
          fontFamily: labelStyle.uiFont,
          getTextAnchor: 'middle',
          getAlignmentBaseline: 'center',
          pickable: false,
        }),
      );
    }

    const rank = (id: string) => id.startsWith('traffic-comparison') ? 3
      : id.startsWith('traffic-highlight') ? 2 : id.startsWith('traffic-flight-path') ? 0.5 : id.startsWith('traffic-flight') ? 1 : 0;
    return result.sort((a, b) => rank(a.id) - rank(b.id));
  }, [
    labelStyle,
    selectedComparisonKey,
    comparisonPaths,
    comparisonDots,
    comparisonOrigins,
    useFlightCorridor,
    useRouteCorridor,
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
    highlightArrows,
    flightOriginData,
  ]);

  return {
    layers,
    isBulkFlights,
    isBulkRoutes,
    originBadgeCount: flightOriginData.length,
  };
}
