import { useMapLabelStyle } from './useMapLabelStyle';
import type { Layer } from '@deck.gl/core';
import { renderDeckBatch } from './deckSceneRenderer';
import { buildTrafficScene, splitTrajectories } from './trafficScene';
import type { MapFlightEntry, TrafficRouteEntry } from '@/api/types';
import type { RouteComparisonTrajectory } from '@/api/types';
import { useMemo } from 'react';
import {
  buildComparisonTrafficData,
  trajectoryPresentation,
  pathPresentation,
  buildTrafficHighlightData,
  type TrafficTargetRef,
} from './trafficLayerData';

export interface TrafficDeckLayersOptions {
  flights: Map<string, MapFlightEntry>;
  routes: Map<string, TrafficRouteEntry>;
  comparisonTrajectories: Map<string, RouteComparisonTrajectory>;
  spreadRoutes: boolean;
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
  hoveredTarget,
  clickedTarget,
  selectedComparisonKey,
}: TrafficDeckLayersOptions): TrafficDeckLayersResult {
  const labelStyle = useMapLabelStyle();
  const paths = useMemo(() => pathPresentation(flights, routes, spreadRoutes), [flights, routes, spreadRoutes]);
  const flight = useMemo(() => trajectoryPresentation(flights), [flights]);
  const trajectories = useMemo(() => splitTrajectories(flight.flightTrajData), [flight.flightTrajData]);
  const hoveredFlight = hoveredTarget?.kind === 'flight' ? hoveredTarget.key : undefined;
  const comparison = useMemo(
    () => buildComparisonTrafficData(comparisonTrajectories, selectedComparisonKey, hoveredFlight),
    [comparisonTrajectories, selectedComparisonKey, hoveredFlight],
  );
  const highlight = useMemo(
    () => buildTrafficHighlightData(hoveredTarget ?? clickedTarget, paths.byId, flight.flightByKey, flights),
    [hoveredTarget, clickedTarget, paths.byId, flight.flightByKey, flights],
  );
  const layers = useMemo(
    () => buildTrafficScene(paths, flight, comparison, labelStyle, highlight, trajectories).map(renderDeckBatch),
    [paths, flight, comparison, labelStyle, highlight, trajectories],
  );
  return { layers, isBulkFlights: flight.isBulkFlights, isBulkRoutes: paths.isBulkRoutes,
    originBadgeCount: flight.flightOriginData.length };
}
