import { formatRouteOd } from '@/domain/features';
import { flightGeometryOptions } from '@/features/flights/flightQueries';
import { routeGeometryOptions } from '@/features/routes/routeQueries';
import { mapActions } from '@/state/map/mapActions';
import type { MapFlightInput, MapRouteInput } from '@/state/map/useMapLayerStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import type { QueryClient } from '@tanstack/react-query';

export interface FlightLoadTarget { flight_key: string; label?: string; pathVisible?: boolean }
export interface RouteLoadTarget { route_id: string; label?: string; matches_current_graph?: boolean }

export async function loadFlightEntry(client: QueryClient, item: FlightLoadTarget, signal?: AbortSignal): Promise<MapFlightInput> {
  signal?.throwIfAborted();
  const geometry = await client.fetchQuery(flightGeometryOptions(item.flight_key));
  signal?.throwIfAborted();
  return { geometry, label: item.label || geometry.flight_id, trajectoryVisible: true, pathVisible: item.pathVisible ?? true };
}
export async function loadRouteEntry(client: QueryClient, item: RouteLoadTarget, signal?: AbortSignal): Promise<MapRouteInput> {
  signal?.throwIfAborted();
  if (item.matches_current_graph === false) throw new Error('该路径属于历史机场图版本，无法在当前地图上渲染');
  const geometry = await client.fetchQuery(routeGeometryOptions(item.route_id));
  signal?.throwIfAborted();
  return { geometry, label: item.label || formatRouteOd(geometry.route), visible: true };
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
