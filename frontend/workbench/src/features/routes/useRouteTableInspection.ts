import { inspectionMetadata, useInspectionNavigation } from '@/features/shared/useInspectionNavigation';
import { useInspectionGeometry } from '@/features/shared/useInspectionGeometry';
import { selectMapCategory } from '@/state/flights/useMapViewStore';
import { useRouteInspectionShortcuts } from './useRouteInspectionShortcuts';
import { useEffect, useMemo } from 'react';
import { routeGeometryOptions, routeQueryKeys } from '@/api/routeQueries';
import { formatRouteOd } from '@/domain/features';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useMapLayerStore, useResolvedMapRoutes, type MapRouteMeta } from '@/state/map/useMapLayerStore';
import type { useRouteLibraryController } from './useRouteLibraryController';

export function useRouteTableInspection(controller: ReturnType<typeof useRouteLibraryController>, openLayout: () => void, revealRoutes: (showMap?: boolean) => void = openLayout) {
  const tableSource = useRouteTableInspectionStore(store => store.active);
  const visibility = useRouteTableInspectionStore(store => store.visibility);
  const manual = useMapLayerStore(store => store.routesLayer.entries);
  const { loadRoutesBatch } = useMapEntries();
  const rows = controller.displayRows;
  const metadata = useMemo(() => {
    const table = tableSource ? new Map<string, MapRouteMeta>(rows.map(({ item }, slot) => [item.route_id, {
      label: formatRouteOd(item), slot, visible: true,
    }])) : null;
    return inspectionMetadata(table, manual, visibility);
  }, [tableSource, rows, manual, visibility]);
  const entries = useResolvedMapRoutes(metadata);
  const navigation = useInspectionNavigation({
    useStore: useRouteTableInspectionStore, category: 'routes', metadata, entries, openLayout,
    loading: controller.loading, page: controller.page,
    totalPages: controller.data?.total_pages ?? 0, setPage: controller.setPage,
  });
  const geometry = useInspectionGeometry(navigation, routeQueryKeys, routeGeometryOptions,
    (missing, signal) => loadRoutesBatch(missing.map(route_id => ({ route_id })), signal));
  const { currentKey } = navigation;
  useEffect(() => {
    if (!currentKey) return;
    const state = useRouteInspectionStore.getState();
    if (state.inspectedRouteId !== null && state.inspectedRouteId !== currentKey) routeInspectionActions.inspectFlights(currentKey);
    if (state.autoOverlayOnStep) routeInspectionActions.selectComparison(currentKey, null);
    else if (state.comparisonRouteId && state.comparisonRouteId !== currentKey) routeInspectionActions.clearComparison();
  }, [currentKey]);
  const openSupport = (routeId: string, fromTable = false) => {
    selectMapCategory('routes');
    if (fromTable && !tableSource) useRouteTableInspectionStore.getState().start(routeId);
    else navigation.select(routeId);
    routeInspectionActions.inspectFlights(routeId);
    revealRoutes();
  };
  const locateSupportRoute = (routeId: string) => {
    revealRoutes(true);
    navigation.select(routeId);
    navigation.focus(routeId);
  };
  const reviewNext = useRouteInspectionShortcuts(navigation, controller, openSupport);
  return { ...navigation, ...geometry, openSupport, locateSupportRoute, rows, reviewNext, review: controller.applyReview, savingReview: controller.savingReview };
}
export type RouteTableInspection = ReturnType<typeof useRouteTableInspection>;
