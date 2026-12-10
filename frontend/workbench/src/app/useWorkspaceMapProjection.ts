import { useFlightMapProjection } from '@/features/flights/FlightWorkspace';
import { useRouteMapProjection } from '@/features/routes/RouteWorkspace';
import { useMapCategoryProjection } from '@/features/map/useMapCategoryProjection';
import { useWorkspaceMapLayers } from '@/state/map/useMapLayerStore';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import type { RouteComparisonTrajectory } from '@/api/types';

const EMPTY_COMPARISONS = new Map<string, RouteComparisonTrajectory>();

/** Final map projection and command sources are shared by the canvas and browser probes. */
export function useWorkspaceMapProjection() {
  const flight = useFlightMapProjection();
  const route = useRouteMapProjection();
  const manual = useWorkspaceMapLayers();
  const comparison = useRouteComparison();
  const category = useMapCategoryProjection(
    flight?.visibleFlights ?? manual.visibleMapFlights,
    route?.visibleRoutes ?? manual.visibleMapRoutes,
    (route ? route.visible : manual.routeVisible) ? comparison.trajectories : EMPTY_COMPARISONS,
  );
  return {
    flights: category.flights, routes: category.routes, comparisonTrajectories: category.comparisons,
    flightFocusEntries: flight?.entries ?? manual.flightEntries,
    routeFocusEntries: route?.entries ?? manual.routeEntries,
    focusFlightRequest: flight ? flight.focusRequest : manual.flightFocusRequest,
    focusRouteRequest: route ? route.focusRequest : manual.routeFocusRequest,
    fitMapVersion: flight ? 0 : manual.flightFitVersion,
    fitRoutesVersion: route ? 0 : manual.routeFitVersion,
    flightFocusScope: flight ? 'inspection' : 'manual',
    routeFocusScope: route ? 'inspection' : 'manual',
    flightFocusEnabled: category.flightFocusEnabled && (flight?.visible ?? manual.flightVisible),
    routeFocusEnabled: category.routeFocusEnabled && (route?.visible ?? manual.routeVisible),
  };
}
