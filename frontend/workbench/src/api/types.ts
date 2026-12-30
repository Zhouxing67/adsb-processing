import type { components as Api } from './generated/workbench';

export type PointGeometry = Api['schemas']['PointGeometry'];
export type LineGeometry = Api['schemas']['LineStringGeometry'];
export interface GeoFeature<G, P = Record<string, unknown>> { type: 'Feature'; geometry: G; properties: P }

export type ODSnapshot = Api['schemas']['ODSnapshot'];
export type ODBackfillRequest = Api['schemas']['ODBackfillRequest'];
export type ODBackfillResult = Api['schemas']['ODBackfillResult'];
export type NodeId = Api['schemas']['NodeIdField'];
export type EdgeIdentity = Api['schemas']['EdgeIdentity'];
export type NodeProperties = Api['schemas']['NodeProperties'];
export type EdgeProperties = Api['schemas']['EdgeProperties'];
export type SourceEdgeFeature = Api['schemas']['SourceEdgeFeature'];
export type SourceEdgeFeatureCollection = Api['schemas']['SourceEdgeFeatureCollection'];
export type DeriveSourcePreview = Api['schemas']['DeriveSourcePreviewResponse'];
export type DeriveEndpointPreview = Api['schemas']['DeriveEndpointPreviewResponse'];
export type DeriveEndpointSpec = Api['schemas']['DeriveEndpointSpecRequest'];
export type StandCluster = Api['schemas']['StandClusterResponse'];
export type WorkbenchState = Api['schemas']['WorkbenchStateResponse'];
export type FlightItem = Api['schemas']['FlightCatalogueItemResponse'];
export type FlightCatalogue = Api['schemas']['FlightCatalogueResponse'];
export type FlightGeometry = Api['schemas']['FlightGeometryResponse'];
export type FlightGeometryBatchResponse = Api['schemas']['FlightGeometryBatchResponse'];
export interface MapFlightEntry {
  geometry: FlightGeometry; label: string; slot: number;
  trajectoryVisible: boolean; pathVisible: boolean;
}
export type FlightDetail = Api['schemas']['FlightDetailResponse'];
export type MatchStatus = Api['schemas']['MatchStatusResponse'];
export type StemItem = Api['schemas']['StemItem'];
export type RouteItem = Api['schemas']['RouteItemResponse'];
export type RouteList = Api['schemas']['RouteListResponse'];
export type RouteCoverage = Api['schemas']['RouteCoverageResponse'];
export type DetectRouteAnomaliesRequest = Partial<Api['schemas']['DetectRouteAnomaliesRequest']>;
export type RouteAnomalyResult = Api['schemas']['DetectRouteAnomaliesResponse'];
export type BatchRouteReviewResponse = Api['schemas']['BatchUpdateRouteReviewResponse'];
export type RouteGeometry = Api['schemas']['RouteGeometryResponse'];
export type CompactRouteBatchResponse = Api['schemas']['CompactRouteBatchResponse'];
export type RouteReviewUpdate = Api['schemas']['UpdateRouteReviewRequest'];
export type MatchIssueList = Api['schemas']['MatchIssueListResponse'];
export type MatchIssueMutation = Api['schemas']['MatchIssueMutationResponse'];
export interface MapRouteEntry {
  geometry: RouteGeometry; label: string; slot: number; visible: boolean;
}
export type SelectedFeature = GeoFeature<PointGeometry, NodeProperties> | GeoFeature<LineGeometry, EdgeProperties>;

// Rendering only. A stem has no review status or editable route record.
export type TrafficRouteEntry = MapRouteEntry | {
  geometry: { path: RouteGeometry['path'] };
  label: string;
  movement: string;
  color: string;
  visible: boolean;
  owner: string;
  foreground?: boolean;
};

export interface RouteComparisonTrajectory {
  flightKey: string;
  label: string;
  slot: number;
  geometry: FlightGeometry;
}

export type SharpTurnIssue = Api['schemas']['SharpTurnIssueResponse'];
export type ComplexJunctionCluster = Api['schemas']['ComplexJunctionClusterResponse'];
