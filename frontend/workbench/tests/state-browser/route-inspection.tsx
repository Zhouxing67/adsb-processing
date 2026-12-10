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
import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import { useMapFocus } from '@/features/map/useMapFocus';
import { DEFAULT_CAMERA } from '@/features/map/deckViewport';

const noop = async () => {};
const viewport = () => ({ width: 800, height: 600 });
const Camera = memo(function Camera({ projection }: { projection: ReturnType<typeof useRouteMapProjection> }) {
  const renders = useRef(0); renders.current++;
  const routesRef = useRef(new Map<string, MapRouteEntry>()); routesRef.current = projection?.visibleRoutes ?? new Map();
  const flightsRef = useRef(new Map<string, MapFlightEntry>());
  const zoomLockedRef = useRef(false);
  const [camera, updateCamera] = useState(DEFAULT_CAMERA);
  useMapFocus({ routesRef, flightsRef, zoomLockedRef, getViewportSize: viewport, updateCamera,
    focusRouteRequest: projection?.focusRequest, fitRoutesVersion: 0, fitMapVersion: 0 });
  return <><output data-testid="route-camera">{JSON.stringify(camera)}</output>
    <output data-testid="route-map-renders">{renders.current}</output>
    <button onClick={() => updateCamera(current => ({ ...current, longitude: 110, zoom: 12 }))}>pan route camera</button></>;
});
function Content({ layout }: { layout: string }) {
  const state = useWorkbenchState();
  const projection = useRouteMapProjection();
  const flightProjection = useFlightMapProjection();
  const current = useRouteTableInspectionStore(store => store.currentRouteId);
  const active = useRouteTableInspectionStore(store => store.active);
  const flightActive = useFlightInspectionStore(store => store.active);
  const manual = useMapLayerStore(store => store.routesLayer);
  const inspected = useRouteInspectionStore(store => store.inspectedRouteId);
  const comparison = useRouteInspectionStore(store => store.comparisonRouteId);
  return <>
    <Camera projection={projection} />
    <output data-testid="route-current">{current}</output><output data-testid="route-active">{String(active)}</output>
    <output data-testid="flight-active">{String(flightActive)}</output><output data-testid="route-layout">{layout}</output>
    <output data-testid="route-manual">{[...manual.entries.keys()].join(',')}</output><output data-testid="route-manual-isolated">{manual.isolatedKey}</output>
    <output data-testid="route-visible">{[...projection?.visibleRoutes.keys() ?? manual.entries.keys()].join(',')}</output>
    <output data-testid="route-focus">{projection?.focusRequest?.seq ?? 0}</output>
    <output data-testid="route-inspected">{inspected}</output><output data-testid="route-comparison">{comparison}</output>
    <output data-testid="flight-visible">{flightProjection ? 'active' : 'inactive'}</output>
    <button onClick={() => { mapActions.setRoute({ routeId: 'BACKGROUND', value: { label: 'background', visible: true } }); mapActions.isolateRoute({ routeId: 'BACKGROUND' }); }}>seed route canvas</button>
    <button onClick={() => routeInspectionActions.setAutoOverlayOnStep(true)}>auto overlay routes</button>
    <div style={{ display: 'flex', height: 700 }}>
      <aside data-testid="route-rail" style={{ width: 330, display: 'flex', flexDirection: 'column' }}>
        {state && <WorkspaceMapSelectionRail state={state} layers={{} as LayerSettings} onLayers={() => {}} submitMatches={noop} splitView onOpenDetail={noop} />}
      </aside>
      <div data-testid="route-table" style={{ width: 950, position: 'relative' }}><WorkspaceRouteLibraryPanel /></div>
    </div>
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
