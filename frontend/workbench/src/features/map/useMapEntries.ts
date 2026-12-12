import { pendingMapSignal } from '@/state/map/mapActions';
import { workbenchStateOptions } from '@/api/workbenchQueries';
import type { EdgeCollectionLike, EdgeGeometryIndex, NodeCollectionLike } from '@/domain/edgeGeometryIndex';
import { buildEdgeGeometryIndex } from '@/domain/edgeGeometryIndex';
import type { QueryClient } from '@tanstack/react-query';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef } from 'react';
import type { FlightLoadTarget, RouteLoadTarget } from './mapEntries';
import {
  ensureRouteOnMap,
  loadFlightEntriesBatch,
  loadFlightEntry,
  loadRouteEntriesBatch,
  loadRouteEntry,
} from './mapEntries';

const indexes = new WeakMap<EdgeCollectionLike, { nodes: NodeCollectionLike; index: EdgeGeometryIndex }>();

async function getEdgeIndex(client: QueryClient): Promise<EdgeGeometryIndex> {
  const { edges, nodes } = await client.ensureQueryData(workbenchStateOptions());
  const cached = indexes.get(edges);
  if (cached?.nodes === nodes) return cached.index;
  const index = buildEdgeGeometryIndex(edges, nodes);
  indexes.set(edges, { nodes, index });
  return index;
}

function combineSignals(primary: AbortSignal, secondary?: AbortSignal): AbortSignal {
  return secondary ? AbortSignal.any([primary, secondary]) : primary;
}

/** Cancels consumers on unmount/scope changes; shared Query reads keep their own lifetime. */
export function useMapEntries(scope?: string) {
  const client = useQueryClient();
  const controllerRef = useRef<AbortController | null>(null);
  const getSignal = useCallback(() => {
    if (!controllerRef.current) controllerRef.current = new AbortController();
    return controllerRef.current.signal;
  }, []);

  useEffect(() => {
    if (!controllerRef.current || controllerRef.current.signal.aborted) {
      controllerRef.current = new AbortController();
    }
    const current = controllerRef.current;
    return () => current.abort();
  }, [scope]);

  const loadFlight = useCallback(
    (item: FlightLoadTarget, signal?: AbortSignal) =>
      loadFlightEntry(client, item, AbortSignal.any([combineSignals(getSignal(), signal), pendingMapSignal('flights')])),
    [client, getSignal],
  );
  const loadRoute = useCallback(
    (item: RouteLoadTarget, signal?: AbortSignal) =>
      loadRouteEntry(client, item, AbortSignal.any([combineSignals(getSignal(), signal), pendingMapSignal('routes')])),
    [client, getSignal],
  );
  const loadFlightsBatch = useCallback(
    async (items: FlightLoadTarget[], signal?: AbortSignal) => {
      const consumer = combineSignals(getSignal(), signal);
      consumer.throwIfAborted();
      return loadFlightEntriesBatch(client, items, await getEdgeIndex(client), consumer);
    },
    [client, getSignal],
  );
  const loadRoutesBatch = useCallback(
    async (items: RouteLoadTarget[], signal?: AbortSignal) => {
      const consumer = combineSignals(getSignal(), signal);
      consumer.throwIfAborted();
      return loadRouteEntriesBatch(client, items, await getEdgeIndex(client), consumer);
    },
    [client, getSignal],
  );
  const ensureRoute = useCallback(
    (item: RouteLoadTarget) => ensureRouteOnMap(client, item, AbortSignal.any([getSignal(), pendingMapSignal('routes')])),
    [client, getSignal],
  );
  return { loadFlight, loadRoute, loadFlightsBatch, loadRoutesBatch, ensureRoute };
}
