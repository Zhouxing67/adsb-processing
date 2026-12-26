import type { BatchRouteReviewResponse, CompactRouteBatchResponse, DetectRouteAnomaliesRequest, FlightCatalogue, FlightDetail, FlightGeometry, FlightGeometryBatchResponse, ImportRoutesRequest, ImportRoutesSummary, MatchIssueList, MatchIssueMutation, MatchStatus, RouteAnomalyResult, RouteCoverage, RouteGeometry, RouteItem, RouteList, RouteReviewUpdate, WorkbenchState } from './types';
import type { components as Api, paths as Paths, operations as Operations } from './generated/workbench';

type ApiErrorDetail = Api['schemas']['ErrorDetail'];
type PostOperation<P extends keyof Paths> = Paths[P] extends { post: infer Operation } ? Operation : never;
type PostRequest<P extends keyof Paths> = PostOperation<P> extends {
  requestBody: { content: { 'application/json': infer Body } };
} ? Body : never;
export type GraphPostPath = {
  [P in keyof Paths]: [PostRequest<P>] extends [never] ? never
    : PostRequest<P> extends { expected_revision: number } ? P : never;
}[keyof Paths];
export type GraphPostRequest<P extends GraphPostPath> = PostOperation<P> extends {
  requestBody: { content: { 'application/json': infer Body } };
} ? Body : never;
export type GraphPostResponse<P extends GraphPostPath> = PostOperation<P> extends {
  responses: { 200: { content: { 'application/json': infer Body } } };
} ? Body : never;
export type GraphPostInput<P extends GraphPostPath> = Omit<GraphPostRequest<P>, 'expected_revision'> & {
  expected_revision?: number;
};
export type FlightSelectionQuery = NonNullable<Operations['flight_selection_api_flight_selection_get']['parameters']['query']>;
export type FlightCatalogueQuery = NonNullable<Operations['flights_catalogue_api_flights_get']['parameters']['query']>;
export type RouteSelectionQuery = NonNullable<Operations['route_selection_api_route_selection_get']['parameters']['query']>;
export type RouteListQuery = NonNullable<Operations['routes_list_api_routes_get']['parameters']['query']>;

export class ApiError extends Error {
  readonly status: number;
  readonly detail?: ApiErrorDetail;
  constructor(message: string, status: number, detail?: ApiErrorDetail) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}
function errorDetail(value: unknown): ApiErrorDetail | undefined {
  if (!value || typeof value !== 'object') return undefined;
  const detail = value as Record<string, unknown>;
  if (typeof detail.code !== 'string' || typeof detail.message !== 'string' || !detail.context || typeof detail.context !== 'object') return undefined;
  return detail as ApiErrorDetail;
}
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (response.status === 204) return undefined as T;
  const payload = await response.json().catch(() => null) as { detail?: unknown } | null;
  if (!response.ok) {
    const detail = errorDetail(payload?.detail);
    throw new ApiError(detail?.message ?? '请求失败', response.status, detail);
  }
  return payload as T;
}
function json(method: string, body: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
}
function queryString(params: FlightCatalogueQuery | FlightSelectionQuery | RouteListQuery | RouteSelectionQuery): string {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue;
    if (Array.isArray(value)) value.forEach(item => query.append(name, String(item)));
    else query.set(name, String(value));
  }
  return query.toString();
}
export const api = {
  stems: (signal?: AbortSignal) => request<Api['schemas']['StemCatalogue']>('/api/routes/stems', { signal }),
  pathParts: (kind: 'route_id' | 'flight_key', id: string, signal?: AbortSignal) =>
    request<Api['schemas']['PathPartsResponse']>(`/api/path-parts?${kind}=${encodeURIComponent(id)}`, { signal }),
  clearGraphRoutes: (graph_id: string) => request<Api['schemas']['ClearGraphRoutesResponse']>('/api/routes/clear', json('POST', { graph_id })),
  state: (signal?: AbortSignal) => request<WorkbenchState>('/api/state', { signal }),
  catalogue: (params: FlightCatalogueQuery, signal?: AbortSignal) => request<FlightCatalogue>(`/api/flights?${queryString(params)}`, { signal }),
  filteredFlights: (params: FlightSelectionQuery, signal?: AbortSignal) => request<Api['schemas']['FlightSelectionResponse']>(`/api/flight-selection?${queryString(params)}`, { signal }),
  geometry: (key: string, signal?: AbortSignal) => request<FlightGeometry>(`/api/flights/${encodeURIComponent(key)}/geometry`, { signal }),
  flightGeometriesBatch: (flight_keys: string[], signal?: AbortSignal) =>
    request<FlightGeometryBatchResponse>('/api/flights/geometry-batch', { ...json('POST', { flight_keys }), signal }),
  surface: (key: string, paths: boolean, signal?: AbortSignal) =>
    request<Api['schemas']['FlightSurfaceResponse']>(`/api/flights/${encodeURIComponent(key)}/surface?paths=${paths}`, { signal }),
  detail: (key: string, allFields = false, signal?: AbortSignal) =>
    request<FlightDetail>(`/api/flights/${encodeURIComponent(key)}?all_fields=${allFields}`, { signal }),
  moveObservation: (key: string, id: string, body: Api['schemas']['MoveObservationRequest']) =>
    request<void>(`/api/flights/${encodeURIComponent(key)}/observations/${id}/move`, json('POST', body)),
  deleteObservation: (key: string, id: string) =>
    request<void>(`/api/flights/${encodeURIComponent(key)}/observations/${id}`, { method: 'DELETE' }),
  updateStand: (key: string, stand_position: string | null) => request<void>(`/api/flights/${encodeURIComponent(key)}/stand`, json('PATCH', { stand_position })),
  updateStandsBatch: (flight_keys: string[], stand_position: string | null) =>
    request<Api['schemas']['BatchUpdateStandResponse']>('/api/flights/stands/batch', json('PATCH', { flight_keys, stand_position })),
  updateRunway: (key: string, runway: string | null) => request<void>(`/api/flights/${encodeURIComponent(key)}/runway`, json('PATCH', { runway })),
  updateRunwaysBatch: (flight_keys: string[], runway: string | null) =>
    request<Api['schemas']['BatchUpdateRunwayResponse']>('/api/flights/runways/batch', json('PATCH', { flight_keys, runway })),
  previewOD: (
    flight_keys: string[],
    field: Api['schemas']['ODBackfillRequest']['field'] = 'both',
    signal?: AbortSignal,
  ) => request<Api['schemas']['ODSnapshot'][]>('/api/od-backfill/preview', { ...json('POST', { flight_keys, field }), signal }),
  backfillOD: (body: Api['schemas']['ODBackfillRequest']) =>
    request<Api['schemas']['ODBackfillResult']>('/api/od-backfill', json('POST', body)),
  recommendStands: (key: string, signal: AbortSignal) =>
    request<Api['schemas']['StandRecommendations']>(`/api/flights/${encodeURIComponent(key)}/stand-recommendations`, { signal }),
  submitMatches: (flight_keys: string[], force = false) => request<Api['schemas']['MatchSubmissionResponse']>('/api/matches', json('POST', { flight_keys, force })),
  matchStatus: (signal?: AbortSignal) => request<MatchStatus>('/api/matches', { signal }),

  routes: (params: RouteListQuery, signal?: AbortSignal) => request<RouteList>(`/api/routes?${queryString(params)}`, { signal }),
  filteredRoutes: (params: RouteSelectionQuery, signal?: AbortSignal) =>
    request<Api['schemas']['RouteSelectionResponse']>(`/api/route-selection?${queryString(params)}`, { signal }),
  routeCoverage: (signal?: AbortSignal) => request<RouteCoverage>('/api/routes/coverage', { signal }),
  routeGeometry: (routeId: string, signal?: AbortSignal) => request<RouteGeometry>(`/api/routes/${encodeURIComponent(routeId)}/geometry`, { signal }),
  compactRoutesBatch: (route_ids: string[], signal?: AbortSignal) =>
    request<CompactRouteBatchResponse>('/api/routes/compact-batch', { ...json('POST', { route_ids }), signal }),
  updateRouteReview: (routeId: string, body: RouteReviewUpdate) => request<RouteItem>(`/api/routes/${encodeURIComponent(routeId)}`, json('PATCH', body)),
  detectRouteAnomalies: (body: DetectRouteAnomaliesRequest, signal?: AbortSignal) =>
    request<RouteAnomalyResult>('/api/routes/detect-anomalies', { ...json('POST', body), signal }),
  batchUpdateRouteReview: (route_ids: string[], status: string | null, note?: string | null, clear_note = false) =>
    request<BatchRouteReviewResponse>('/api/routes/batch-review', json('POST', { route_ids, status, note, clear_note })),
  importMatchedRoutes: (body: ImportRoutesRequest = {}) =>
    request<ImportRoutesSummary>('/api/routes/import-matches', json('POST', body)),
  matchIssues: (signal?: AbortSignal) => request<MatchIssueList>('/api/match-issues', { signal }),
  addMatchIssues: (flight_keys: string[], reason?: string | null) => request<MatchIssueMutation>('/api/match-issues', json('POST', { flight_keys, reason: reason ?? null })),
  removeMatchIssues: (flight_keys: string[]) => request<MatchIssueMutation>('/api/match-issues/remove', json('POST', { flight_keys })),
  topologyDiagnostics: (params?: { max_turn_angle_deg?: number; short_edge_m?: number }, signal?: AbortSignal) => {
    const search = new URLSearchParams();
    if (params?.max_turn_angle_deg !== undefined) search.set('max_turn_angle_deg', String(params.max_turn_angle_deg));
    if (params?.short_edge_m !== undefined) search.set('short_edge_m', String(params.short_edge_m));
    const qs = search.toString();
    return request<Api['schemas']['TopologyDiagnosticsResponse']>(
      qs ? `/api/topology-diagnostics?${qs}` : '/api/topology-diagnostics',
      { signal },
    );
  },
  sourceEdges: (signal?: AbortSignal) => request<Api['schemas']['SourceEdgesResponse']>('/api/source-edges', { signal }),
  graphCommand: <P extends GraphPostPath>(path: P, body: GraphPostRequest<P>, signal?: AbortSignal) =>
    request<GraphPostResponse<P>>(path, { ...json('POST', body), signal }),
};
