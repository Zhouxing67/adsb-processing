import { loadMapBatch } from './mapBatch';
import { api } from '@/api/client';
import { flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import { routeGeometryOptions, routeQueryKeys } from '@/api/routeQueries';
import type { FlightGeometry, RouteGeometry } from '@/api/types';
import type { EdgeGeometryIndex } from '@/domain/edgeGeometryIndex';
import {
  buildFlightFeatureCollectionFromCompact,
  buildPathFeatureCollectionFromEdges,
} from '@/domain/edgeGeometryIndex';
import { formatFlightLabel, formatRouteOd } from '@/domain/features';
import { mapActions } from '@/state/map/mapActions';
import type { MapFlightInput, MapRouteInput } from '@/state/map/useMapLayerStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import type { QueryClient } from '@tanstack/react-query';

export const FLIGHT_BATCH_SIZE = 300;
export interface FlightLoadTarget { flight_key: string; label?: string; pathVisible?: boolean }
export interface RouteLoadTarget { route_id: string; label?: string; matches_current_graph?: boolean }

export async function loadFlightEntry(client: QueryClient, item: FlightLoadTarget, signal?: AbortSignal): Promise<MapFlightInput> {
  signal?.throwIfAborted();
  const geometry = await client.fetchQuery(flightGeometryOptions(item.flight_key));
  signal?.throwIfAborted();
  return { label: item.label || formatFlightLabel(geometry), trajectoryVisible: true, pathVisible: item.pathVisible ?? true };
}

export async function loadRouteEntry(client: QueryClient, item: RouteLoadTarget, signal?: AbortSignal): Promise<MapRouteInput> {
  signal?.throwIfAborted();
  if (item.matches_current_graph === false) throw new Error('该路径属于历史机场图版本，无法在当前地图上渲染');
  const geometry = await client.fetchQuery(routeGeometryOptions(item.route_id));
  signal?.throwIfAborted();
  return { label: item.label || formatRouteOd(geometry.route), visible: true };
}

export async function loadRouteEntriesBatch(
  client: QueryClient,
  items: RouteLoadTarget[],
  edgeIndex: EdgeGeometryIndex,
  signal?: AbortSignal,
): Promise<Array<{ key: string; value: MapRouteInput }>> {
  signal?.throwIfAborted();
  const validItems = items.filter(item => item.matches_current_graph !== false);
  if (validItems.length === 0) return [];
  const labelById = new Map(validItems.map(item => [item.route_id, item.label]));
  const response = await api.compactRoutesBatch(
    validItems.map(item => item.route_id),
    signal,
  );
  signal?.throwIfAborted();
  return response.items.map(compact => {
    const path = buildPathFeatureCollectionFromEdges(compact.edges, edgeIndex);
    const geometry: RouteGeometry = { route: compact.route, path };
    client.setQueryData(routeQueryKeys.geometry(compact.route.route_id), geometry);
    const label = labelById.get(compact.route.route_id) || formatRouteOd(compact.route);
    return {
      key: compact.route.route_id,
      value: { label, visible: true },
    };
  });
}

export async function loadFlightEntriesBatch(
  client: QueryClient,
  items: FlightLoadTarget[],
  edgeIndex: EdgeGeometryIndex,
  signal?: AbortSignal,
): Promise<Array<{ key: string; value: MapFlightInput }>> {
  signal?.throwIfAborted();
  if (items.length === 0) return [];
  const targetByKey = new Map(items.map(item => [item.flight_key, {
    item, before: client.getQueryState(flightQueryKeys.geometry(item.flight_key)),
  }]));
  const response = await api.flightGeometriesBatch(
    items.map(item => item.flight_key),
    signal,
  );
  signal?.throwIfAborted();
  return response.items.map(compact => {
    const target = targetByKey.get(compact.flight_key);
    const key = flightQueryKeys.geometry(compact.flight_key);
    const flight = buildFlightFeatureCollectionFromCompact(
      compact.trajectory,
      compact.origin,
      compact.flight_key,
    );
    const path = compact.path_edges
      ? buildPathFeatureCollectionFromEdges(compact.path_edges, edgeIndex, compact.flight_key)
      : null;
    const geometry: FlightGeometry = {
      flight_key: compact.flight_key,
      flight_id: compact.flight_id,
      flight_number: compact.flight_number,
      flight,
      path,
      match: compact.match,
    };
    // An older page load must not replace a match refresh or a subsequent edit.
    const current = client.getQueryState(key);
    if (current?.data === target?.before?.data && (!current?.isInvalidated || target?.before?.isInvalidated)) {
      client.setQueryData(key, geometry);
    }
    return {
      key: compact.flight_key,
      value: {
        label: target?.item.label || formatFlightLabel(compact),
        trajectoryVisible: true,
        pathVisible: target?.item.pathVisible ?? true,
      },
    };
  });
}

// Manual layers and inspection pages also have disabled observers. An active-only
// invalidation would miss them, while invalidating the entire prefix refetches unrelated flights.
export async function refreshMatchedFlights(
  client: QueryClient,
  queued: readonly string[],
  signal: AbortSignal,
  fetchBatch: (items: FlightLoadTarget[], signal: AbortSignal) => Promise<Array<{ key: string; value: MapFlightInput }>>,
) {
  const affected = new Set(queued);
  const prefix = flightQueryKeys.geometries();
  const items: FlightLoadTarget[] = [];
  const pending: Promise<void>[] = [];
  for (const query of client.getQueryCache().findAll({ queryKey: prefix })) {
    const key = query.queryKey[prefix.length];
    if (query.queryKey.length !== prefix.length + 1 || typeof key !== 'string' || !affected.has(key)) continue;
    if (query.state.fetchStatus !== 'idle') pending.push(query.cancel({ revert: true }));
    query.invalidate();
    if (query.getObserversCount()) items.push({ flight_key: key });
  }
  await Promise.all(pending);
  if (!items.length || signal.aborted) return;
  if (items.length === 1) {
    await client.fetchQuery(flightGeometryOptions(items[0].flight_key));
    return;
  }
  const { failed } = await loadMapBatch({ items, signal, fetchBatch, batchSize: FLIGHT_BATCH_SIZE });
  if (failed) throw new Error(`未能刷新 ${failed} 班航班的地图数据`);
}

export async function ensureRouteOnMap(client: QueryClient, item: RouteLoadTarget, signal?: AbortSignal) {
  signal?.throwIfAborted();
  if (item.matches_current_graph === false) return false;
  if (!useMapLayerStore.getState().routesLayer.entries.has(item.route_id)) {
    const value = await loadRouteEntry(client, item, signal);
    if (!useMapLayerStore.getState().routesLayer.entries.has(item.route_id)) mapActions.setRoute({ routeId: item.route_id, value });
  }
  return true;
}

export function isAborted(error: unknown): boolean {
  return error instanceof Error && error.name === 'AbortError';
}
