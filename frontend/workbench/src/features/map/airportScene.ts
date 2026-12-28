import { routingScene } from './routingScene';
import { buildEdgeScene, buildNodeScene, buildSourceData, buildSourceScene, prepareAirportScene } from './graphScene';
import { buildPreviewScene } from './previewScene';
import { buildAirportScene, hasTraffic, showStands, type MapSceneInput } from './sceneInput';
import type { SceneStyle } from './sceneStyle';
import { buildComparisonTrafficData, pathPresentation, trajectoryPresentation } from './trafficLayerData';
import { buildTrafficScene } from './trafficScene';
import type { SceneBatch, SceneRenderer } from './sceneBatch';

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
  const paths = pathPresentation(input.flights, input.routes, input.spreadRoutes);
  const flight = trajectoryPresentation(input.flights);
  const comparison = buildComparisonTrafficData(input.comparisonTrajectories, input.selectedComparisonKey);
  const traffic = buildTrafficScene(paths, flight, comparison, style);
  const batches = buildAirportScene(sourceEdgesInteractive, { ...graph, traffic, previews });
  const stands = showStands(visibility) ? prepared.stands : [];
  return {
    batches, stands,
    visitBounds(visit: (lng: number, lat: number) => void) {
      visitGeometry(batches, visit);
    },
  };
}

function visitGeometry(batches: SceneBatch[], visit: (lng: number, lat: number) => void) {
  const visitor: SceneRenderer<void> = {
    path: batch => {
      for (const d of batch.data) for (const coord of batch.getPath(d)) visit(...coord);
    },
    polygon: batch => {
      for (const d of batch.data) for (const coord of batch.getPolygon(d)) visit(...coord);
    },
    circle: batch => batch.data.forEach(d => visit(...batch.getPosition(d))),
    text: batch => batch.data.forEach(d => visit(...batch.getPosition(d))),
    arrow: batch => batch.data.forEach(d => visit(...batch.getPosition(d))),
  };
  for (const batch of batches) batch.render(visitor);
}
