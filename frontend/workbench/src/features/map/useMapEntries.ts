import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { buildEdgeGeometryIndex } from '@/domain/edgeGeometryIndex';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef } from 'react';
import type { FlightLoadTarget, RouteLoadTarget } from './mapEntries';
import {
  ensureRouteOnMap,
  loadFlightEntriesBatch,
  loadFlightEntry,
  loadRouteEntriesBatch,
  loadRouteEntry,
} from './mapEntries';

function combineSignals(primary: AbortSignal, secondary?: AbortSignal): AbortSignal {
  if (!secondary) return primary;
  if (typeof AbortSignal.any === 'function') {
    return AbortSignal.any([primary, secondary]);
  }
  const combined = new AbortController();
  const abort = () => combined.abort();
  if (primary.aborted || secondary.aborted) {
    combined.abort();
    return combined.signal;
  }
  primary.addEventListener('abort', abort, { once: true });
  secondary.addEventListener('abort', abort, { once: true });
  return combined.signal;
}

/** Cancels consumers on unmount/scope changes; shared Query reads keep their own lifetime. */
export function useMapEntries(scope?: string) {
  const client = useQueryClient();
  const workbenchState = useWorkbenchState();
  const edgeIndex = useMemo(
    () => buildEdgeGeometryIndex(workbenchState?.edges, workbenchState?.nodes),
    [workbenchState?.edges, workbenchState?.nodes],
  );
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
      loadFlightEntry(client, item, combineSignals(getSignal(), signal)),
    [client, getSignal],
  );
  const loadRoute = useCallback(
    (item: RouteLoadTarget, signal?: AbortSignal) =>
      loadRouteEntry(client, item, combineSignals(getSignal(), signal)),
    [client, getSignal],
  );
  const loadFlightsBatch = useCallback(
    (items: FlightLoadTarget[], signal?: AbortSignal) =>
      loadFlightEntriesBatch(items, edgeIndex, combineSignals(getSignal(), signal)),
    [edgeIndex, getSignal],
  );
  const loadRoutesBatch = useCallback(
    (items: RouteLoadTarget[], signal?: AbortSignal) =>
      loadRouteEntriesBatch(items, edgeIndex, combineSignals(getSignal(), signal)),
    [edgeIndex, getSignal],
  );
  const ensureRoute = useCallback(
    (item: RouteLoadTarget) => ensureRouteOnMap(client, item, getSignal()),
    [client, getSignal],
  );
  return { loadFlight, loadRoute, loadFlightsBatch, loadRoutesBatch, ensureRoute };
}
