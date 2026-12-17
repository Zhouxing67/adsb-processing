import { FLOW_CORRIDOR_THRESHOLD } from './pathOverlay';
import { trafficZoom } from './sceneInput';
import { useMapLabelStyle } from './useMapLabelStyle';
import type { Layer } from '@deck.gl/core';
import { renderDeckBatch } from './deckSceneRenderer';
import { buildTrafficScene, splitTrajectories } from './trafficScene';
import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import type { RouteComparisonTrajectory } from '@/api/types';
import { useMemo } from 'react';
import {
  buildComparisonTrafficData,
  flightPresentation,
  routePresentation,
  buildTrafficHighlightData,
  type TrafficTargetRef,
} from './trafficLayerData';

export interface TrafficDeckLayersOptions {
  flights: Map<string, MapFlightEntry>;
  routes: Map<string, MapRouteEntry>;
  comparisonTrajectories: Map<string, RouteComparisonTrajectory>;
  spreadRoutes: boolean;
  deckZoom: number;
  hoveredTarget: TrafficTargetRef | null;
  clickedTarget: TrafficTargetRef | null;
  selectedComparisonKey: string | null;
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
  selectedComparisonKey,
}: TrafficDeckLayersOptions): TrafficDeckLayersResult {
  const labelStyle = useMapLabelStyle();
  const needsRouteZoom = useMemo(() => {
    if (!spreadRoutes) return false;
    let count = 0;
    for (const route of routes.values()) {
      if (route.visible && ++count >= FLOW_CORRIDOR_THRESHOLD) return false;
    }
    return count > 0;
  }, [routes, spreadRoutes]);
  const spreadZoom = needsRouteZoom ? trafficZoom(deckZoom) : 0;

  const route = useMemo(() => routePresentation(routes, spreadRoutes, spreadZoom), [routes, spreadRoutes, spreadZoom]);
  const flight = useMemo(() => flightPresentation(flights, spreadRoutes), [flights, spreadRoutes]);
  const trajectories = useMemo(() => splitTrajectories(flight.flightTrajData), [flight.flightTrajData]);
  const hoveredFlight = hoveredTarget?.kind === 'flight' ? hoveredTarget.key : undefined;
  const comparison = useMemo(
    () => buildComparisonTrafficData(comparisonTrajectories, selectedComparisonKey, hoveredFlight),
    [comparisonTrajectories, selectedComparisonKey, hoveredFlight],
  );
  const highlight = useMemo(
    () => buildTrafficHighlightData(hoveredTarget ?? clickedTarget, route.routeByKey, flight.flightByKey, flights),
    [hoveredTarget, clickedTarget, route.routeByKey, flight.flightByKey, flights],
  );
  const layers = useMemo(
    () => buildTrafficScene(route, flight, comparison, labelStyle, highlight, trajectories).map(renderDeckBatch),
    [route, flight, comparison, labelStyle, highlight, trajectories],
  );
  return { layers, isBulkFlights: flight.isBulkFlights, isBulkRoutes: route.isBulkRoutes,
    originBadgeCount: flight.flightOriginData.length };
}
