import type { FlightItem } from '@/api/types';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import { routeInspectionActions } from '@/state/routes/useRouteInspectionStore';
import { showError } from '@/state/notifications/useStatusStore';
import { useEffect } from 'react';

export { ROUTE_COMPARISON_LIMIT } from '@/state/routes/useRouteComparison';

/** Queries load the current selection; late responses only update their own cache. */
export function useRouteComparisonOverlay() {
  const comparison = useRouteComparison();
  useEffect(() => {
    if (comparison.error) showError(comparison.error.message);
  }, [comparison.error]);

  const toggleTopFlights = (routeId: string) => {
    routeInspectionActions.toggleTopComparison(routeId);
  };
  const toggleSingleFlight = (routeId: string, item: FlightItem) => {
    routeInspectionActions.toggleComparisonFlight(routeId, item.flight_key, comparison.flightKeys);
  };
  return {
    loadingRouteId: comparison.loading ? comparison.routeId : null,
    toggleTopFlights, toggleSingleFlight,
  };
}
