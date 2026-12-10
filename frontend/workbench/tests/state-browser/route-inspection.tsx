import { useWorkspaceMapProjection } from '@/app/useWorkspaceMapProjection';
import { routeQueryKeys } from '@/api/routeQueries';
import { flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import { useQueryClient } from '@tanstack/react-query';
import { useDeckTrafficLayers } from '@/features/map/useDeckTrafficLayer';
import { ShortcutHelp } from '@/features/layout/ShortcutHelp';
import { RouteFlightsPanel } from '@/features/routes/RouteFlightsPanel';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import { useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { memo, useCallback, useRef, useState } from 'react';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { RouteWorkspaceProvider, WorkspaceRouteLibraryPanel, useRouteMapProjection } from '@/features/routes/RouteWorkspace';
import { FlightWorkspaceProvider, WorkspaceMapSelectionRail, WorkspaceFlightPanel, useFlightMapProjection } from '@/features/flights/FlightWorkspace';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import type { LayerSettings } from '@/features/graph-editor/Inspector';
import { useMapFocus } from '@/features/map/useMapFocus';
import { DEFAULT_CAMERA } from '@/features/map/deckViewport';

const noop = async () => {};
const viewport = () => ({ width: 800, height: 600 });
const Camera = memo(function Camera() {
  const projection = useWorkspaceMapProjection();
  const renders = useRef(0); renders.current++;
  const routesRef = useRef(projection.routes); routesRef.current = projection.routes;
  const flightsRef = useRef(projection.flights); flightsRef.current = projection.flights;
  const zoomLockedRef = useRef(false);
  const [camera, updateCamera] = useState(DEFAULT_CAMERA);
  useMapFocus({ ...projection, routesRef, flightsRef, zoomLockedRef, getViewportSize: viewport, updateCamera });
  return <><output data-testid="route-camera">{JSON.stringify(camera)}</output>
    <output data-testid="route-map-renders">{renders.current}</output>
    <output data-testid="map-focus-flight">{projection.focusFlightRequest?.seq ?? 0}</output>
    <output data-testid="map-focus-route">{projection.focusRouteRequest?.seq ?? 0}</output>
    <button onClick={() => updateCamera(current => ({ ...current, longitude: 110, zoom: 12 }))}>pan route camera</button></>;
});
function Content({ layout }: { layout: string }) {
  const client = useQueryClient();
  const [refreshed, setRefreshed] = useState(0);
  const [railOpen, setRailOpen] = useState(true);
  const flightKey = useFlightInspectionStore(store => store.currentKey);
  const flightLayer = useMapLayerStore(store => store.flightsLayer);
  const flightManual = useMapLayerStore(store => store.flightsLayer.entries);
  const flightIsolated = useMapLayerStore(store => store.flightsLayer.isolatedKey);
  const queued = useStandAssignStore(store => store.queuedKeys);
  const error = useStatusStore(store => store.error);
  const state = useWorkbenchState();
  const projection = useRouteMapProjection();
  const flightProjection = useFlightMapProjection();
  const workspaceProjection = useWorkspaceMapProjection();
  const categoryProjection = { ...workspaceProjection, comparisons: workspaceProjection.comparisonTrajectories };
  const deck = useDeckTrafficLayers({ flights: categoryProjection.flights, routes: categoryProjection.routes,
    comparisonTrajectories: categoryProjection.comparisons, spreadRoutes: false, deckZoom: 16,
    hoveredTarget: null, clickedTarget: null });
  const selectedComparisonKey = useRouteInspectionStore(store => store.selectedComparisonKey);
  const current = useRouteTableInspectionStore(store => store.currentRouteId);
  const active = useRouteTableInspectionStore(store => store.active);
  const flightActive = useFlightInspectionStore(store => store.active);
  const manual = useMapLayerStore(store => store.routesLayer);
  const inspected = useRouteInspectionStore(store => store.inspectedRouteId);
  const comparison = useRouteInspectionStore(store => store.comparisonRouteId);
  const canvasSnapshot = (layer: typeof manual | ReturnType<typeof useMapLayerStore.getState>['flightsLayer']) => JSON.stringify({
    entries: [...layer.entries], visible: layer.visible, isolatedKey: layer.isolatedKey,
    focusRequest: layer.focusRequest, fitVersion: layer.fitVersion,
  });
  return <>
    <button onClick={async () => {
      await Promise.all([client.invalidateQueries({ queryKey: routeQueryKeys.geometries() }),
        client.invalidateQueries({ queryKey: flightQueryKeys.geometries() })]);
      setRefreshed(value => value + 1);
    }}>refresh map geometries</button>
    <output data-testid="map-refreshed">{refreshed}</output>
    <output data-testid="route-canvas-snapshot">{canvasSnapshot(manual)}</output>
    <output data-testid="flight-canvas-snapshot">{canvasSnapshot(flightLayer)}</output>
    <button onClick={() => { mapActions.fitRoutes({ preserveView: true }); mapActions.focusRoute({ routeId: 'BACKGROUND', preserveView: true }); }}>seed route focus history</button>
    <button onClick={async () => {
      await client.fetchQuery(flightGeometryOptions('BACKGROUND'));
      mapActions.fitFlights({ preserveView: true }); mapActions.focusFlight({ key: 'BACKGROUND', preserveView: true });
    }}>seed flight focus history</button>
    <button onClick={() => mapActions.focusRoute({ routeId: 'R2', preserveView: true })}>locate manual R2</button>
    <output data-testid="category-flights">{[...categoryProjection.flights.keys()].join(',')}</output>
    <output data-testid="category-routes">{[...categoryProjection.routes.keys()].join(',')}</output>
    <output data-testid="category-comparisons">{[...categoryProjection.comparisons.keys()].join(',')}</output>
    <output data-testid="traffic-layer-order">{deck.layers.map(layer => layer.id).join(',')}</output>
    <output data-testid="comparison-selected">{selectedComparisonKey}</output>
    <ShortcutHelp />
    <button onClick={() => setRailOpen(value => !value)}>toggle test rail</button>
    <output data-testid="shortcut-error">{error}</output>
    <output data-testid="flight-current">{flightKey}</output>
    <output data-testid="flight-manual">{[...flightManual.keys()].join(',')}</output>
    <output data-testid="flight-manual-isolated">{flightIsolated}</output>
    <output data-testid="route-existing-meta">{JSON.stringify(manual.entries.get('R2'))}</output>
    <output data-testid="flight-existing-meta">{JSON.stringify(flightManual.get('F1'))}</output>
    <output data-testid="flight-queued">{[...queued].join(',')}</output>
    <output data-testid="flight-focus">{flightProjection?.focusRequest?.seq ?? 0}</output>
    <output data-testid="flight-trajectory">{String(flightProjection?.visibleFlights.get(flightKey ?? '')?.trajectoryVisible)}</output>
    <output data-testid="flight-path">{String(flightProjection?.visibleFlights.get(flightKey ?? '')?.pathVisible)}</output>
    <Camera />
    <output data-testid="route-current">{current}</output><output data-testid="route-active">{String(active)}</output>
    <output data-testid="flight-active">{String(flightActive)}</output><output data-testid="route-layout">{layout}</output>
    <output data-testid="route-manual">{[...manual.entries.keys()].join(',')}</output><output data-testid="route-manual-isolated">{manual.isolatedKey}</output>
    <output data-testid="route-visible">{[...projection?.visibleRoutes.keys() ?? manual.entries.keys()].join(',')}</output>
    <output data-testid="route-focus">{projection?.focusRequest?.seq ?? 0}</output>
    <output data-testid="route-inspected">{inspected}</output><output data-testid="route-comparison">{comparison}</output>
    <output data-testid="flight-visible">{flightProjection ? 'active' : 'inactive'}</output>
    <button onClick={() => { mapActions.setRoute({ routeId: 'BACKGROUND', value: { label: 'background', visible: true } }); mapActions.isolateRoute({ routeId: 'BACKGROUND' }); }}>seed route canvas</button>
    <button onClick={() => {
      mapActions.setRoute({ routeId: 'R2', value: { label: 'original route', visible: false } });
      mapActions.addFlights({ entries: [
        { key: 'BACKGROUND', value: { label: 'background flight', trajectoryVisible: true, pathVisible: true } },
        { key: 'F1', value: { label: 'original flight', trajectoryVisible: false, pathVisible: false } },
      ] });
      mapActions.isolateFlight({ key: 'BACKGROUND' });
    }}>seed page pins</button>
    <button onClick={() => routeInspectionActions.setAutoOverlayOnStep(true)}>auto overlay routes</button>
    <div style={{ display: 'flex', height: 700 }}>
      <aside data-testid="route-rail" style={{ width: 330, display: 'flex', flexDirection: 'column' }}>
        {state && railOpen && <WorkspaceMapSelectionRail state={state} layers={{} as LayerSettings} onLayers={() => {}} submitMatches={noop} splitView onOpenDetail={noop} />}
      </aside>
      <div data-testid="route-table" style={{ width: 950, position: 'relative' }}><WorkspaceRouteLibraryPanel /></div>
    </div>
    {inspected && <div data-testid="related-panel" style={{ height: 600, width: 400 }}>
      <RouteFlightsPanel routeId={inspected} splitView onOpenDetail={noop} onClose={() => routeInspectionActions.inspectFlights(null)} />
    </div>}
    <div data-testid="flight-table" style={{ position: 'relative', height: 500 }}><WorkspaceFlightPanel tracking={false} progress={null} submitMatches={noop} onOpenDetail={noop} /></div>
  </>;
}
export function RouteInspectionHarness() {
  const [layout, setLayout] = useState('routes');
  const routeLayout = useCallback(() => setLayout('map,routes'), []);
  const flightLayout = useCallback(() => setLayout('map,flights'), []);
  return <RouteWorkspaceProvider active splitView openLayout={routeLayout}>
    <FlightWorkspaceProvider active splitView openLayout={flightLayout} onOpenDetail={noop} submitMatches={noop}>
      <Content layout={layout} />
    </FlightWorkspaceProvider>
  </RouteWorkspaceProvider>;
}
