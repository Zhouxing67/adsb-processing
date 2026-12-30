import type { Layer } from '@deck.gl/core';
import type { NumberedObservationPick } from './deckViewport';
import type { TrafficTargetRef } from './trafficLayerData';
import type { RouteComparisonTrajectory } from '@/api/types';
import type { FocusRequest } from '@/state/map/mapLayerCollection';
import type { FocusFeatureRequest } from '@/state/workbench/types';
import type {
  LineGeometry,
  MapFlightEntry,
  TrafficRouteEntry,
  PointGeometry,
  SelectedFeature,
  SourceEdgeFeature,
  SourceEdgeFeatureCollection,
  WorkbenchState,
} from '../../api/types';
import type { GeoBounds } from '../../domain/geometry';

export interface MapPreviewLine {
  geometry: LineGeometry | PointGeometry;
  color?: string;
  emphasis?: boolean;
  dashed?: boolean;
}

export interface MapHighlightState {
  overlays: MapPreviewLine[];
  suppressIncident?: boolean;
}

export const EMPTY_MAP_HIGHLIGHT: MapHighlightState = { overlays: [] };

export interface MapObservationData {
  layers: Layer[];
  points: NumberedObservationPick[];
  selectedId: string | null;
  flights: Map<string, MapFlightEntry>;
  showNumbers: boolean;
  numberCount: number;
}

export interface MapViewProps {
  routing?: import('./routingScene').RoutingOverlay;
  observation?: MapObservationData;
  railHoveredTarget?: TrafficTargetRef | null;
  selectedComparisonKey?: string | null;
  observationAnchor?(node: HTMLDivElement | null): void;
  onObservationClick?(id: string): void;
  state: WorkbenchState;
  flights: Map<string, MapFlightEntry>;
  routes?: Map<string, TrafficRouteEntry>;
  comparisonTrajectories?: Map<string, RouteComparisonTrajectory>;
  baseLayer?: 'none' | 'osm' | 'satellite';
  showTaxiways?: boolean;
  showRunways?: boolean;
  showRunwayInterfaces?: boolean;
  showRunwayLabels?: boolean;
  showSourceEdges?: boolean;
  sourceEdges?: SourceEdgeFeatureCollection | null;
  sourceEdgesInteractive?: boolean;
  selectedSourceEdgeId?: string | null;
  showParking?: boolean;
  showStandLabels?: boolean;
  showClusterLabels?: boolean;
  showIntermediateNodes?: boolean;
  spreadRoutes?: boolean;
  colorByCluster?: boolean;
  zoomLocked?: boolean;
  boxSelectEnabled?: boolean;
  boxSelectSticky?: boolean;
  mapId?: string;
  selected?: SelectedFeature[];
  highlightOverlays?: MapPreviewLine[];
  suppressIncidentHighlight?: boolean;
  drawPoints?: Array<[number, number]>;
  previewOverlays?: MapPreviewLine[];
  flightFocusEntries?: Map<string, MapFlightEntry>;
  routeFocusEntries?: Map<string, TrafficRouteEntry>;
  routeFocusEnabled?: boolean;
  flightFocusEnabled?: boolean;
  focusFlightRequest?: FocusRequest | null;
  focusRouteRequest?: FocusRequest | null;
  focusFeatureRequest?: FocusFeatureRequest | null;
  fitMapVersion?: number;
  fitRoutesVersion?: number;
  onFeature(feature: SelectedFeature, clickPoint?: [number, number]): void;
  onSourceEdgeClick?(matches: SourceEdgeFeature[], clickPoint: [number, number]): void;
  onMapClick?(longitude: number, latitude: number): void;
  onBoxSelect?(bounds: GeoBounds): void;
  onComparisonFlightClick?(flightKey: string): void;
  onFlightClick?(flightKey: string): void;
  onRouteClick?(routeId: string): void;
}
