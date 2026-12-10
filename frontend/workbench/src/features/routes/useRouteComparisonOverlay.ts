import type { FlightItem } from '@/api/types';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import { routeInspectionActions } from '@/state/routes/useRouteInspectionStore';
import { ROUTE_COMPARISON_LIMIT } from '@/state/routes/useRouteComparison';
import { showError } from '@/state/notifications/useStatusStore';
import { useEffect } from 'react';

export { ROUTE_COMPARISON_LIMIT } from '@/state/routes/useRouteComparison';

/** Queries load the current selection; late responses only update their own cache. */
export function useRouteComparisonOverlay() {
  const comparison = useRouteComparison();
  useEffect(() => {
    if (comparison.error) showError(comparison.error.message);
  }, [comparison.error]);

  const overlayTopFlights = (routeId: string, options?: { items?: FlightItem[] }) => {
    const keys = options?.items?.slice(0, ROUTE_COMPARISON_LIMIT).map(item => item.flight_key) ?? null;
    routeInspectionActions.selectComparison(routeId, keys);
  };
  const toggleTopFlights = (routeId: string, options?: { items?: FlightItem[] }) => {
    if (!options?.items) { routeInspectionActions.toggleTopComparison(routeId); return; }
    if (comparison.routeId === routeId) routeInspectionActions.clearComparison();
    else overlayTopFlights(routeId, options);
  };
  const toggleSingleFlight = (routeId: string, item: FlightItem) => {
    routeInspectionActions.toggleComparisonFlight(routeId, item.flight_key, comparison.flightKeys);
  };
  return {
    loadingRouteId: comparison.loading ? comparison.routeId : null,
    overlayTopFlights, toggleTopFlights, toggleSingleFlight,
  };
}
