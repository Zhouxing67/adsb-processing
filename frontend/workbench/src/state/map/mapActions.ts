import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { selectMapCategory } from '@/state/flights/useMapViewStore';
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

const pendingAdds = { flights: new AbortController(), routes: new AbortController() };

export function pendingMapSignal(domain: keyof typeof pendingAdds) {
  return pendingAdds[domain].signal;
}

function clearMap(domain: keyof typeof pendingAdds) {
  pendingAdds[domain].abort();
  pendingAdds[domain] = new AbortController();
  applyMapAction({ type: domain === 'flights' ? 'clear-map-flights' : 'clear-map-routes' });
}

// Map collection transitions stay in mapLayerCollection; this layer coordinates navigation and notifications.
function applyMapAction(action: MapLayerAction) {
  if (['focus-flight', 'fit-map-flights', 'highlight-flight'].includes(action.type)) selectMapCategory('flights');
  if (['focus-route', 'fit-map-routes', 'highlight-route'].includes(action.type)) selectMapCategory('routes');
  const before = useMapLayerStore.getState();
  switch (action.type) {
    case 'map-flight': case 'map-flights-batch': case 'replace-map-flights-batch':
    case 'remove-map-flights-batch': case 'clear-map-flights': case 'highlight-flight':
    case 'map-route': case 'map-routes-batch': case 'replace-map-routes-batch':
    case 'remove-map-routes-batch': case 'clear-map-routes': case 'highlight-route':
      before.dispatchMapLayer(action);
  }
  const flights = useFlightInspectionStore.getState();
  const routes = useRouteTableInspectionStore.getState();
  switch (action.type) {
    case 'map-flight':
      if (action.value && !before.flightsLayer.entries.has(action.key)) { flights.stop(); flights.select(action.key); }
      break;
    case 'map-flights-batch':
      if (action.entries.length) { flights.stop(); flights.showAll(); }
      break;
    case 'replace-map-flights-batch':
      flights.stop();
      if (action.isolateFirst && action.entries.length) flights.select(action.entries[0].key);
      else flights.fit();
      break;
    case 'isolate-flight':
      flights.stop(); if (action.key) flights.select(action.key); else flights.showAll(); break;
    case 'focus-flight':
      flights.stop(); flights.select(action.key); flights.focus(action.key); break;
    case 'fit-map-flights': flights.fit(); break;
    case 'toggle-map-flights-group': flights.toggleVisible(); break;
    case 'map-route':
      if (action.value && !before.routesLayer.entries.has(action.routeId)) { routes.stop(); routes.select(action.routeId); }
      break;
    case 'map-routes-batch':
      if (action.entries.length) { routes.stop(); routes.showAll(); }
      break;
    case 'replace-map-routes-batch':
      routes.stop();
      if (action.isolateFirst && action.entries.length) routes.select(action.entries[0].routeId);
      else routes.fit();
      break;
    case 'isolate-route':
      routes.stop(); if (action.routeId) routes.select(action.routeId); else routes.showAll(); break;
    case 'focus-route':
      routes.stop(); routes.select(action.routeId); routes.focus(action.routeId); break;
    case 'fit-map-routes': routes.fit(); break;
    case 'toggle-map-routes-group': routes.toggleVisible(); break;
  }
  clearComparisonForMapChange(action);
  const statusStore = useStatusStore.getState();

  switch (action.type) {
    case 'replace-map-flights-batch':
      if (!action.preserveView) navigateTo('map');
      break;
    case 'isolate-flight':
      statusStore.setStatus(action.key ? '仅显示所选航班' : '已显示全部航班');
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
      statusStore.setStatus(flights.visible ? '已隐藏地图航班图层' : '已显示地图航班图层');
      break;
    case 'replace-map-routes-batch':
      if (!action.preserveView) navigateTo('map');
      break;
    case 'isolate-route':
      statusStore.setStatus(action.routeId ? '仅显示所选路径' : '已显示全部路径');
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
      statusStore.setStatus(routes.visible ? '已隐藏地图路径图层' : '已显示地图路径图层');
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
  clearFlights: () => clearMap('flights'),
  isolateFlight: (input: MapActionInput<'isolate-flight'>) => applyMapAction({ type: 'isolate-flight', ...input }),
  highlightFlight: (input: MapActionInput<'highlight-flight'>) => applyMapAction({ type: 'highlight-flight', ...input }),
  focusFlight: (input: MapActionInput<'focus-flight'>) => applyMapAction({ type: 'focus-flight', ...input }),
  fitFlights: (input: MapActionInput<'fit-map-flights'>) => applyMapAction({ type: 'fit-map-flights', ...input }),
  toggleFlights: () => applyMapAction({ type: 'toggle-map-flights-group' }),
  setRoute: (input: MapActionInput<'map-route'>) => applyMapAction({ type: 'map-route', ...input }),
  addRoutes: (input: MapActionInput<'map-routes-batch'>) => applyMapAction({ type: 'map-routes-batch', ...input }),
  replaceRoutes: (input: MapActionInput<'replace-map-routes-batch'>) => applyMapAction({ type: 'replace-map-routes-batch', ...input }),
  removeRoutes: (input: MapActionInput<'remove-map-routes-batch'>) => applyMapAction({ type: 'remove-map-routes-batch', ...input }),
  clearRoutes: () => clearMap('routes'),
  isolateRoute: (input: MapActionInput<'isolate-route'>) => applyMapAction({ type: 'isolate-route', ...input }),
  highlightRoute: (input: MapActionInput<'highlight-route'>) => applyMapAction({ type: 'highlight-route', ...input }),
  focusRoute: (input: MapActionInput<'focus-route'>) => applyMapAction({ type: 'focus-route', ...input }),
  fitRoutes: (input: MapActionInput<'fit-map-routes'>) => applyMapAction({ type: 'fit-map-routes', ...input }),
  toggleRoutes: () => applyMapAction({ type: 'toggle-map-routes-group' }),
};
