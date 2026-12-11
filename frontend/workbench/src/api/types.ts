import type { components as Api } from './generated/workbench';

export type PointGeometry = Api['schemas']['PointGeometry'];
export type LineGeometry = Api['schemas']['LineStringGeometry'];
export type GeoJsonFeatureCollection = Api['schemas']['GeoJsonFeatureCollection'];
export interface GeoFeature<G, P = Record<string, unknown>> { type: 'Feature'; geometry: G; properties: P }

export type ODCandidate = Api['schemas']['ODCandidate'];
export type ODReviewRequest = Api['schemas']['ODReviewRequest'];
export type NodeId = Api['schemas']['NodeIdField'];
export type EdgeIdentity = Api['schemas']['EdgeIdentity'];
export type NodeProperties = Api['schemas']['NodeProperties'];
export type EdgeProperties = Api['schemas']['EdgeProperties'];
export type SourceEdgeFeature = Api['schemas']['SourceEdgeFeature'];
export type SourceEdgeFeatureCollection = Api['schemas']['SourceEdgeFeatureCollection'];
export type SourceEdgesResponse = Api['schemas']['SourceEdgesResponse'];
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
export type RouteItem = Api['schemas']['RouteItemResponse'];
export type RouteList = Api['schemas']['RouteListResponse'];
export type RouteCoverage = Api['schemas']['RouteCoverageResponse'];
export type DetectRouteAnomaliesRequest = Partial<Api['schemas']['DetectRouteAnomaliesRequest']>;
export type RouteAnomalyResult = Api['schemas']['DetectRouteAnomaliesResponse'];
export type RouteAnomalyItem = Api['schemas']['RouteAnomalyItemResponse'];
export type BatchRouteReviewResponse = Api['schemas']['BatchUpdateRouteReviewResponse'];
export type RouteGeometry = Api['schemas']['RouteGeometryResponse'];
export type CompactRouteBatchResponse = Api['schemas']['CompactRouteBatchResponse'];
export type RouteFlights = Api['schemas']['RouteFlightsResponse'];
export type RouteReviewUpdate = Api['schemas']['UpdateRouteReviewRequest'];
export type ImportRoutesRequest = Api['schemas']['ImportMatchesToRouteLibraryRequest'];
export type ImportRoutesSummary = Api['schemas']['ImportRoutesSummaryResponse'];
export type MatchIssueList = Api['schemas']['MatchIssueListResponse'];
export type MatchIssueMutation = Api['schemas']['MatchIssueMutationResponse'];
export interface MapRouteEntry {
  geometry: RouteGeometry; label: string; slot: number; visible: boolean;
}
export type SelectedFeature = GeoFeature<PointGeometry, NodeProperties> | GeoFeature<LineGeometry, EdgeProperties>;

export interface RouteComparisonTrajectory {
  flightKey: string;
  label: string;
  slot: number;
  geometry: FlightGeometry;
}

export type SharpTurnIssue = Api['schemas']['SharpTurnIssueResponse'];
export type ComplexJunctionCluster = Api['schemas']['ComplexJunctionClusterResponse'];
