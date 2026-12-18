import { routingScene } from './routingScene';
import { buildEdgeScene, buildNodeScene, buildSourceData, buildSourceScene, prepareAirportScene } from './graphScene';
import { buildPreviewScene } from './previewScene';
import { buildAirportScene, hasTraffic, showStands, trafficZoom, type MapSceneInput } from './sceneInput';
import type { SceneStyle } from './sceneStyle';
import { buildComparisonTrafficData, flightPresentation, routePresentation } from './trafficLayerData';
import { buildTrafficScene } from './trafficScene';
import type { SceneBatch, SceneRenderer } from './sceneBatch';
import type { PathCollectionLike } from './pathOverlay';

// One-shot preparation for a fitted viewport. Interactive callers cache the same builders independently.
export function prepareSnapshot(input: MapSceneInput, style: SceneStyle) {
  const { state, sourceEdgesInteractive = false, visibility, colorByCluster } = input;
  const prepared = prepareAirportScene(state);
  const dim = hasTraffic(input);
  const sources = buildSourceData(visibility.sourceEdges, input.sourceEdges, input.selectedSourceEdgeId);
  const graph = {
    sources: buildSourceScene(sources, sourceEdgesInteractive, null),
    edges: buildEdgeScene(prepared, visibility, colorByCluster, dim, null),
    nodes: buildNodeScene(prepared, visibility, colorByCluster, dim, style),
  };
  const previews = [...routingScene(state,input.routing), ...buildPreviewScene({
    state, selected: [], highlightOverlays: input.highlightOverlays ?? [],
    suppressIncidentHighlight: true, drawPoints: [], previewOverlays: [],
  }, style.selectionColor)];
  const flight = flightPresentation(input.flights, input.spreadRoutes);
  const stands = showStands(visibility) ? prepared.stands : [];
  return {
    visitBounds(visit: (lng: number, lat: number) => void) {
      visitGeometry(buildAirportScene(sourceEdgesInteractive, { ...graph, traffic: [], previews }), visit);
      for (const entry of input.flights.values()) {
        if (entry.trajectoryVisible) collectGeoJsonCoords(entry.geometry.flight, visit);
      }
      for (const item of flight.flightPathData) {
        for (const point of item.path) visit(...point);
      }
      for (const entry of input.routes.values()) {
        if (entry.visible) collectGeoJsonCoords(entry.geometry.path, visit);
      }
      for (const entry of input.comparisonTrajectories.values()) collectGeoJsonCoords(entry.geometry.flight, visit);
    },
    atZoom(deckZoom: number) {
      const spreadZoom = trafficZoom(deckZoom);
      const route = routePresentation(input.routes, input.spreadRoutes, spreadZoom);
      const comparison = buildComparisonTrafficData(input.comparisonTrajectories, input.selectedComparisonKey);
      const traffic = buildTrafficScene(route, flight, comparison, style);
      return { batches: buildAirportScene(sourceEdgesInteractive, { ...graph, traffic, previews }), stands, route, flight };
    },
  };
}

function visitGeometry(batches: SceneBatch[], visit: (lng: number, lat: number) => void) {
  const visitor: SceneRenderer<void> = {
    path: batch => {
      for (const d of batch.data) for (const coord of batch.getPath(d)) visit(...coord);
    },
    circle: batch => batch.data.forEach(d => visit(...batch.getPosition(d))),
    text: batch => batch.data.forEach(d => visit(...batch.getPosition(d))),
    arrow: batch => batch.data.forEach(d => visit(...batch.getPosition(d))),
  };
  for (const batch of batches) batch.render(visitor);
}

function collectGeoJsonCoords(
  collection: PathCollectionLike | null | undefined,
  visit: (lng: number, lat: number) => void,
): void {
  if (!collection) return;
  for (const feature of collection.features) {
    if (feature.geometry.type === 'Point') {
      const [lng, lat] = feature.geometry.coordinates as [number, number];
      visit(lng, lat);
    } else if (feature.geometry.type === 'LineString') {
      for (const [lng, lat] of feature.geometry.coordinates as Array<[number, number]>) {
        visit(lng, lat);
      }
    } else if (feature.geometry.type === 'MultiLineString') {
      for (const line of feature.geometry.coordinates as Array<Array<[number, number]>>) {
        for (const [lng, lat] of line) visit(lng, lat);
      }
    }
  }
}
