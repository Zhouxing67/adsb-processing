import type {
  MapFlightEntry,
  MapRouteEntry,
  RouteComparisonTrajectory,
  SourceEdgeFeatureCollection,
  WorkbenchState,
} from '../../api/types';
import type { MapPreviewLine, MapViewProps } from './types';

export interface MapVisibility {
  taxiways: boolean;
  runways: boolean;
  runwayInterfaces: boolean;
  runwayLabels?: boolean;
  parking: boolean;
  standLabels?: boolean;
  intermediateNodes: boolean;
  sourceEdges: boolean;
}

export interface MapSceneInput {
  routing?: MapViewProps['routing'];
  state: WorkbenchState;
  flights: Map<string, MapFlightEntry>;
  routes: Map<string, MapRouteEntry>;
  selectedComparisonKey?: string | null;
  comparisonTrajectories: Map<string, RouteComparisonTrajectory>;
  sourceEdges: SourceEdgeFeatureCollection | null;
  selectedSourceEdgeId?: string | null;
  highlightOverlays?: ReadonlyArray<MapPreviewLine>;
  visibility: MapVisibility;
  colorByCluster: boolean;
  spreadRoutes: boolean;
  sourceEdgesInteractive?: boolean;
}

const EMPTY_ROUTES: Map<string, MapRouteEntry> = new Map();
const EMPTY_COMPARISONS: Map<string, RouteComparisonTrajectory> = new Map();
const EMPTY_PREVIEWS: MapPreviewLine[] = [];

export function normalizeMapSceneInput(view: MapViewProps): MapSceneInput {
  return {
    state: view.state, routing: view.routing,
    flights: view.flights,
    routes: view.routes ?? EMPTY_ROUTES,
    selectedComparisonKey: view.selectedComparisonKey,
    comparisonTrajectories: view.comparisonTrajectories ?? EMPTY_COMPARISONS,
    sourceEdges: view.sourceEdges ?? null,
    sourceEdgesInteractive: view.sourceEdgesInteractive ?? false,
    selectedSourceEdgeId: view.selectedSourceEdgeId ?? null,
    highlightOverlays: view.highlightOverlays ?? EMPTY_PREVIEWS,
    visibility: {
      taxiways: view.showTaxiways ?? true,
      runways: view.showRunways ?? true,
      runwayInterfaces: view.showRunwayInterfaces ?? false,
      runwayLabels: view.showRunwayLabels ?? false,
      parking: view.showParking ?? true,
      standLabels: view.showStandLabels ?? false,
      intermediateNodes: view.showIntermediateNodes ?? false,
      sourceEdges: view.showSourceEdges ?? false,
    },
    colorByCluster: view.colorByCluster ?? false,
    spreadRoutes: view.spreadRoutes ?? true,
  };
}

export function hasTraffic(input: MapSceneInput) {
  return input.flights.size > 0 || input.routes.size > 0 || input.comparisonTrajectories.size > 0;
}

export function showStands(visibility: MapVisibility) {
  return visibility.parking && visibility.standLabels;
}

export function trafficZoom(deckZoom: number) {
  // Deck uses a 512 px world at zoom 0. Traffic offsets use 256 px tiles.
  return deckZoom + 1;
}

interface SceneGroups<T> {
  sources: T[];
  edges: T[];
  nodes: T[];
  traffic: T[];
  previews: T[];
}

export function buildAirportScene<T>(interactiveSources: boolean, groups: SceneGroups<T>) {
  const { sources, edges, nodes, traffic, previews } = groups;
  return interactiveSources
    ? [...edges, ...sources, ...nodes, ...traffic, ...previews]
    : [...sources, ...edges, ...nodes, ...traffic, ...previews];
}
