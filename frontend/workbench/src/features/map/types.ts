import type { RouteComparisonTrajectory } from '@/api/types';
import type { FocusFeatureRequest, FocusFlightRequest } from '@/state/workbench/types';
import type {
  LineGeometry,
  MapFlightEntry,
  MapRouteEntry,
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

export interface MapViewProps {
  state: WorkbenchState;
  flights: Map<string, MapFlightEntry>;
  routes?: Map<string, MapRouteEntry>;
  comparisonTrajectories?: Map<string, RouteComparisonTrajectory>;
  baseLayer?: 'none' | 'osm' | 'satellite';
  showTaxiways?: boolean;
  showRunways?: boolean;
  showRunwayInterfaces?: boolean;
  showSourceEdges?: boolean;
  sourceEdges?: SourceEdgeFeatureCollection | null;
  sourceEdgesInteractive?: boolean;
  selectedSourceEdgeId?: string | null;
  showParking?: boolean;
  showStandLabels?: boolean;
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
  routeFocusEntries?: Map<string, MapRouteEntry>;
  routeFocusScope?: string;
  flightFocusScope?: string;
  routeFocusEnabled?: boolean;
  flightFocusEnabled?: boolean;
  focusFlightRequest?: FocusFlightRequest | null;
  focusRouteRequest?: FocusFlightRequest | null;
  focusFeatureRequest?: FocusFeatureRequest | null;
  fitMapVersion?: number;
  fitRoutesVersion?: number;
  observationLocation?: [number, number] | null;
  onFeature(feature: SelectedFeature, clickPoint?: [number, number]): void;
  onSourceEdgeClick?(matches: SourceEdgeFeature[], clickPoint: [number, number]): void;
  onMapClick(longitude: number, latitude: number): void;
  onBoxSelect?(bounds: GeoBounds): void;
  onComparisonFlightClick?(flightKey: string): void;
  onFlightClick?(flightKey: string): void;
  onRouteClick?(routeId: string): void;
}
