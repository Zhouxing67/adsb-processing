import { useFlightMapProjection } from '@/features/flights/FlightWorkspace';
import { useRouteMapProjection } from '@/features/routes/RouteWorkspace';
import { mapCategoryVisibility, useMapViewStore } from '@/state/flights/useMapViewStore';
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
  const category = useMapViewStore(store => store.category);
  const onlyCurrentCategory = useMapViewStore(store => store.onlyCurrentCategory);
  const visible = mapCategoryVisibility(category, onlyCurrentCategory);
  return {
    flights: visible.flights ? (flight?.visibleEntries ?? EMPTY_FLIGHTS) : EMPTY_FLIGHTS,
    routes: visible.routes ? (route?.visibleEntries ?? EMPTY_ROUTES) : EMPTY_ROUTES,
    comparisonTrajectories: visible.routes && (route?.visible ?? true) ? comparison.trajectories : EMPTY_COMPARISONS,
    flightFocusEntries: flight?.entries ?? EMPTY_FLIGHTS,
    routeFocusEntries: route?.entries ?? EMPTY_ROUTES,
    focusFlightRequest: flight?.focusRequest,
    focusRouteRequest: route?.focusRequest,
    fitMapVersion: flight?.fitVersion ?? 0,
    fitRoutesVersion: route?.fitVersion ?? 0,
    flightFocusEnabled: visible.flights && (flight?.visible ?? true),
    routeFocusEnabled: visible.routes && (route?.visible ?? true),
  };
}
