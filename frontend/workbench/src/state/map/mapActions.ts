import { selectMapCategory } from './useMapDisplayStore';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import type { MapLayerAction } from './useMapLayerStore';
import { useMapLayerStore } from './useMapLayerStore';

type MapActionInput<T extends MapLayerAction['type']> = Omit<Extract<MapLayerAction, { type: T }>, 'type'>;

function clearComparisonForMapChange(action: MapLayerAction) {
  const { comparisonRouteId } = useRouteInspectionStore.getState();
  if (!comparisonRouteId) return;
  switch (action.type) {
    case 'clear-map-routes':
    case 'replace-map-routes-batch':
      routeInspectionActions.clearComparison();
      break;
    case 'remove-map-routes-batch':
      if (action.routeIds.includes(comparisonRouteId)) {
        routeInspectionActions.clearComparison();
      }
      break;
    case 'map-route':
      if (action.value === null && action.routeId === comparisonRouteId) {
        routeInspectionActions.clearComparison();
      }
      break;
    case 'isolate-route':
      if (action.routeId !== comparisonRouteId) {
        routeInspectionActions.clearComparison();
      }
      break;
    default:
      break;
  }
}

// Map collection transitions stay in mapLayerCollection; this layer coordinates navigation and notifications.
function applyMapAction(action: MapLayerAction) {
  if (['focus-flight', 'fit-map-flights', 'highlight-flight'].includes(action.type)) selectMapCategory('flights');
  if (['focus-route', 'fit-map-routes', 'highlight-route'].includes(action.type)) selectMapCategory('routes');
  const before = useMapLayerStore.getState();
  before.dispatchMapLayer(action);
  clearComparisonForMapChange(action);
  const statusStore = useStatusStore.getState();

  switch (action.type) {
    case 'replace-map-flights-batch':
      if (!action.preserveView) navigateTo('map');
      break;
    case 'isolate-flight':
      statusStore.setStatus(action.key ? '仅显示所选航班' : '已恢复全部地图航班');
      break;
    case 'focus-flight':
      if (!action.preserveView) navigateTo('map');
      statusStore.setStatus('已定位航班');
      break;
    case 'fit-map-flights':
      if (!action.preserveView) navigateTo('map');
      statusStore.setStatus('已适配全部地图航班');
      break;
    case 'toggle-map-flights-group':
      statusStore.setStatus(before.flightsLayer.visible ? '已隐藏地图航班图层' : '已显示地图航班图层');
      break;
    case 'replace-map-routes-batch':
      if (!action.preserveView) navigateTo('map');
      break;
    case 'isolate-route':
      statusStore.setStatus(action.routeId ? '仅显示所选路径' : '已恢复全部地图路径');
      break;
    case 'focus-route':
      if (!action.preserveView) navigateTo('map');
      statusStore.setStatus('已定位路径');
      break;
    case 'fit-map-routes':
      if (!action.preserveView) navigateTo('map');
      statusStore.setStatus('已适配全部地图路径');
      break;
    case 'toggle-map-routes-group':
      statusStore.setStatus(before.routesLayer.visible ? '已隐藏地图路径图层' : '已显示地图路径图层');
      break;
    default:
      break;
  }
}

export const mapActions = {
  setFlight: (input: MapActionInput<'map-flight'>) => applyMapAction({ type: 'map-flight', ...input }),
  addFlights: (input: MapActionInput<'map-flights-batch'>) => applyMapAction({ type: 'map-flights-batch', ...input }),
  replaceFlights: (input: MapActionInput<'replace-map-flights-batch'>) => applyMapAction({ type: 'replace-map-flights-batch', ...input }),
  removeFlights: (input: MapActionInput<'remove-map-flights-batch'>) => applyMapAction({ type: 'remove-map-flights-batch', ...input }),
  clearFlights: () => applyMapAction({ type: 'clear-map-flights' }),
  isolateFlight: (input: MapActionInput<'isolate-flight'>) => applyMapAction({ type: 'isolate-flight', ...input }),
  highlightFlight: (input: MapActionInput<'highlight-flight'>) => applyMapAction({ type: 'highlight-flight', ...input }),
  focusFlight: (input: MapActionInput<'focus-flight'>) => applyMapAction({ type: 'focus-flight', ...input }),
  fitFlights: (input: MapActionInput<'fit-map-flights'>) => applyMapAction({ type: 'fit-map-flights', ...input }),
  toggleFlights: () => applyMapAction({ type: 'toggle-map-flights-group' }),
  setRoute: (input: MapActionInput<'map-route'>) => applyMapAction({ type: 'map-route', ...input }),
  addRoutes: (input: MapActionInput<'map-routes-batch'>) => applyMapAction({ type: 'map-routes-batch', ...input }),
  replaceRoutes: (input: MapActionInput<'replace-map-routes-batch'>) => applyMapAction({ type: 'replace-map-routes-batch', ...input }),
  removeRoutes: (input: MapActionInput<'remove-map-routes-batch'>) => applyMapAction({ type: 'remove-map-routes-batch', ...input }),
  clearRoutes: () => applyMapAction({ type: 'clear-map-routes' }),
  isolateRoute: (input: MapActionInput<'isolate-route'>) => applyMapAction({ type: 'isolate-route', ...input }),
  highlightRoute: (input: MapActionInput<'highlight-route'>) => applyMapAction({ type: 'highlight-route', ...input }),
  focusRoute: (input: MapActionInput<'focus-route'>) => applyMapAction({ type: 'focus-route', ...input }),
  fitRoutes: (input: MapActionInput<'fit-map-routes'>) => applyMapAction({ type: 'fit-map-routes', ...input }),
  toggleRoutes: () => applyMapAction({ type: 'toggle-map-routes-group' }),
};
