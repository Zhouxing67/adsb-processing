import type { MapFlightEntry, MapRouteEntry, RouteComparisonTrajectory } from '@/api/types';
import { mapCategoryVisibility, useMapDisplayStore } from '@/state/map/useMapDisplayStore';

const EMPTY_FLIGHTS = new Map<string, MapFlightEntry>();
const EMPTY_ROUTES = new Map<string, MapRouteEntry>();
const EMPTY_COMPARISONS = new Map<string, RouteComparisonTrajectory>();

/** Display gating never mutates collection metadata or focus requests. */
export function useMapCategoryProjection(
  flights: Map<string, MapFlightEntry>, routes: Map<string, MapRouteEntry>,
  comparisons: Map<string, RouteComparisonTrajectory>,
) {
  const category = useMapDisplayStore(store => store.category);
  const onlyCurrentCategory = useMapDisplayStore(store => store.onlyCurrentCategory);
  const visible = mapCategoryVisibility(category, onlyCurrentCategory);
  return {
    flightFocusEnabled: visible.flights, routeFocusEnabled: visible.routes,
    flights: visible.flights ? flights : EMPTY_FLIGHTS,
    routes: visible.routes ? routes : EMPTY_ROUTES,
    comparisons: visible.routes ? comparisons : EMPTY_COMPARISONS,
  };
}
