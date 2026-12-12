import { useFlightMapProjection } from '@/features/flights/FlightWorkspace';
import { useRouteMapProjection } from '@/features/routes/RouteWorkspace';
import { useMapCategoryProjection } from '@/features/map/useMapCategoryProjection';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import type { MapFlightEntry, MapRouteEntry, RouteComparisonTrajectory } from '@/api/types';

const EMPTY_FLIGHTS = new Map<string, MapFlightEntry>();
const EMPTY_ROUTES = new Map<string, MapRouteEntry>();
const EMPTY_COMPARISONS = new Map<string, RouteComparisonTrajectory>();

/** Final map projection and command sources are shared by the canvas and browser probes. */
export function useWorkspaceMapProjection() {
  const flight = useFlightMapProjection();
  const route = useRouteMapProjection();
  const comparison = useRouteComparison();
  const category = useMapCategoryProjection(
    flight?.visibleEntries ?? EMPTY_FLIGHTS,
    route?.visibleEntries ?? EMPTY_ROUTES,
    (route?.visible ?? true) ? comparison.trajectories : EMPTY_COMPARISONS,
  );
  return {
    flights: category.flights, routes: category.routes, comparisonTrajectories: category.comparisons,
    flightFocusEntries: flight?.entries ?? EMPTY_FLIGHTS,
    routeFocusEntries: route?.entries ?? EMPTY_ROUTES,
    focusFlightRequest: flight?.focusRequest,
    focusRouteRequest: route?.focusRequest,
    fitMapVersion: flight?.fitVersion ?? 0,
    fitRoutesVersion: route?.fitVersion ?? 0,
    flightFocusScope: 'flights',
    routeFocusScope: 'routes',
    flightFocusEnabled: category.flightFocusEnabled && (flight?.visible ?? true),
    routeFocusEnabled: category.routeFocusEnabled && (route?.visible ?? true),
  };
}
