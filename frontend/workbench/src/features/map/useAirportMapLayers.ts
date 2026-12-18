import { routingScene } from './routingScene';
import { renderDeckBatch } from './deckSceneRenderer';
import { useMemo } from 'react';
import { buildAirportScene, type MapSceneInput } from './sceneInput';
import type { MapObservationData, MapPreviewLine, MapViewProps } from './types';
import type { TrafficTargetRef } from './trafficLayerData';
import { useDeckTrafficLayers } from './useDeckTrafficLayer';
import { useGraphDeckLayers } from './useGraphDeckLayers';
import { useMapPreviewLayers } from './useMapPreviewLayers';

const EMPTY_SELECTION: NonNullable<MapViewProps['selected']> = [];
const EMPTY_DRAW: [number, number][] = [];
const EMPTY_PREVIEWS: MapPreviewLine[] = [];

interface Interaction {
  hoveredId: string | null;
  hoveredTarget: TrafficTargetRef | null;
  clickedTarget: TrafficTargetRef | null;
  deckZoom: number;
}

export function useAirportMapLayers(input: MapSceneInput, props: MapViewProps, observation: MapObservationData,
  interaction: Interaction) {
  const { sourceEdgesInteractive = false } = input;
  const { baseLayers, sources, edges, nodes, stands } = useGraphDeckLayers(input, props.baseLayer, interaction.hoveredId);
  const traffic = useDeckTrafficLayers({
    flights: observation.flights,
    routes: input.routes,
    comparisonTrajectories: input.comparisonTrajectories,
    spreadRoutes: input.spreadRoutes,
    selectedComparisonKey: input.selectedComparisonKey ?? null,
    ...interaction,
  });
  const previews = useMapPreviewLayers({
    selected: props.selected ?? EMPTY_SELECTION,
    highlightOverlays: input.highlightOverlays ?? EMPTY_PREVIEWS,
    suppressIncidentHighlight: props.suppressIncidentHighlight ?? false,
    drawPoints: props.drawPoints ?? EMPTY_DRAW,
    previewOverlays: props.previewOverlays ?? EMPTY_PREVIEWS,
    state: input.state,
  });
  const routing = useMemo(() => routingScene(input.state, input.routing).map(renderDeckBatch), [input.state, input.routing]);
  const allLayers = useMemo(() => [
    ...baseLayers,
    ...buildAirportScene(sourceEdgesInteractive, { sources, edges, nodes, traffic: traffic.layers, previews: [...routing, ...previews] }),
    ...observation.layers,
  ], [baseLayers, sourceEdgesInteractive, sources, edges, nodes, traffic.layers, routing, previews, observation.layers]);
  return { allLayers, stands, traffic };
}
