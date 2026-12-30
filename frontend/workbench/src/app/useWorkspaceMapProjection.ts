import { useStems } from '@/features/routes/StemWorkspace';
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
  const stems = useStems();
  const flight = useFlightMapProjection();
  const route = useRouteMapProjection();
  const paths = stems?.navigation.projection ?? route;
  const comparison = useRouteComparison();
  const category = useMapViewStore(store => store.category);
  const onlyCurrentCategory = useMapViewStore(store => store.onlyCurrentCategory);
  const visible = mapCategoryVisibility(category, onlyCurrentCategory);
  return {
    flights: visible.flights ? (flight?.visibleEntries ?? EMPTY_FLIGHTS) : EMPTY_FLIGHTS,
    routes: visible.routes ? (stems?.traffic ?? route?.visibleEntries ?? EMPTY_ROUTES) : EMPTY_ROUTES,
    comparisonTrajectories: visible.routes && (paths?.visible ?? true)
      ? stems?.comparison.trajectories ?? comparison.trajectories : EMPTY_COMPARISONS,
    flightFocusEntries: flight?.entries ?? EMPTY_FLIGHTS,
    routeFocusEntries: stems?.targets ?? route?.entries ?? EMPTY_ROUTES,
    focusFlightRequest: flight?.focusRequest,
    focusRouteRequest: paths?.focusRequest,
    fitMapVersion: flight?.fitVersion ?? 0,
    fitRoutesVersion: paths?.fitVersion ?? 0,
    flightFocusEnabled: visible.flights && (flight?.visible ?? true),
    routeFocusEnabled: visible.routes && (paths?.visible ?? true),
  };
}
