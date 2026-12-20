import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { HotkeysProvider } from '@tanstack/react-hotkeys';
import { FlightHotkeys } from '@/app/FlightHotkeys';
import { shortcutActions, hotkeyDefaults } from '@/domain/shortcuts';
import { surfaceBrowseActions } from '@/state/map/useSurfaceBrowseStore';
import { RouteInspectionHarness } from './route-inspection';
import { FlightInspectionHarness } from './flight-inspection';
import { FieldProcessHarness } from './field-process';
import { RetainedHarness } from './retained';
import { FilteringHarness } from './filtering';
import { SelectionMemoryHarness } from './selection';
import { InspectionHarness } from './inspection';
import { useNavigationStore } from '@/state/workbench/useNavigationStore';
import { lazy, memo, StrictMode, Suspense, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { WorkbenchLifecycle } from '@/state/workbench/WorkbenchLifecycle';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore, useResolvedMapFlights } from '@/state/map/useMapLayerStore';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import { useFlightSession } from '@/features/flights/useFlightSession';
import { ObservationView } from '@/features/flights/ObservationView';
import { TooltipProvider } from '@/components/ui/tooltip';
import { flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import type { FlightCatalogue, FlightGeometry } from '@/api/types';
import '@/styles/index.css';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { OperationsHarness } from './operations';

const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
// An inactive catalogue lets the test observe completion invalidation independently of map requests.
client.setQueryData(flightQueryKeys.catalogue({}), { items: [] } as unknown as FlightCatalogue);
const EditorProbe = memo(function EditorProbe() {
  const tool = useEditorStore(store => store.tool);
  const renders = useRef(0);
  renders.current += 1;
  return <><output data-testid="editor-tool">{tool}</output><output data-testid="editor-renders">{renders.current}</output></>;
});
const RouteProbe = memo(function RouteProbe() {
  const coverageOpen = useRouteInspectionStore(store => store.coverageOpen);
  return <output data-testid="coverage-open">{String(coverageOpen)}</output>;
});
const ObservationProbe = lazy(async () => {
  const { useObservationLayers } = await import('@/features/map/useObservationLayers');
  const { selectObservation } = await import('@/state/map/useObservationStore');
  const flights = new Map([['B', { label: 'B', slot: 0, trajectoryVisible: true, pathVisible: false,
    geometry: { flight_key: 'B', flight_id: 'B', flight: { type: 'FeatureCollection', features: [] },
      match: { status: 'unmatched' }, path: null } as FlightGeometry }]]);
  return { default: function Probe() {
    const view = useObservationLayers(flights);
    return <div data-testid="map-points" data-base-trajectory={view.flights === flights}>{view.points.map(point =>
      <button key={point.observationId} data-point-id={point.observationId} aria-pressed={point.observationId === view.selectedId}
        onClick={() => selectObservation(point.observationId, 'map')}>{point.sequence}</button>)}</div>;
  } };
});
function Harness() {
  const session = useFlightSession(null);
  const progress = session.progress;
  const currentView = useNavigationStore(store => store.view);
  const metadata = useMapLayerStore(store => store.flightsLayer.entries);
  const resolvedFlights = useResolvedMapFlights(metadata);
  const comparison = useRouteComparison();
  const geometryStatus = resolvedFlights.get('A')?.geometry.match.status;
  const error = useStatusStore(store => store.error);
  return <>
    <button onClick={mapActions.clearFlights}>clear map</button>
    <button onClick={() => routeInspectionActions.selectComparison('R', ['A'])}>compare A</button>
    <button onClick={() => routeInspectionActions.clearComparison()}>end comparison</button>
    <output data-testid="compared">{[...comparison.trajectories.keys()].join(',')}</output>
    <button onClick={() => useStatusStore.getState().setError(client.getQueryData(flightQueryKeys.geometry('A')) ? 'cached' : 'released')}>probe cache</button>
    <EditorProbe /><RouteProbe />
    {location.search === '?observation-map' && <Suspense><ObservationProbe /></Suspense>}
    <button onClick={() => navigateTo('routes')}>navigate routes</button>
    <button onClick={() => routeInspectionActions.setCoverageOpen(true)}>open coverage</button>
    <button onClick={() => surfaceBrowseActions.setPanel({ panel: 'searchOpen', value: true })}>open search</button>
    <button onClick={() => editorActions.setTool('draw')}>draw tool</button>
    <output data-testid="current-view">{currentView}</output>
    <button onClick={() => void session.openFlightDetail('A')}>open A</button>
    <button onClick={() => void session.openFlightDetail('B')}>open B</button>
    <button onClick={() => {
      client.setQueryDefaults(flightQueryKeys.geometry('A'), flightGeometryOptions('A'));
      client.setQueryData(flightQueryKeys.geometry('A'), {
        flight_key: 'A', flight_id: 'A', flight: { type: 'FeatureCollection', features: [] },
        path: null, match: { status: 'unmatched', task_id: null },
      } as FlightGeometry);
      useMapLayerStore.getState().dispatchMapLayer({ type: 'map-flight', key: 'A', value: {
        label: 'A', trajectoryVisible: true, pathVisible: true,
      } });
    }}>display A</button>
    <button onClick={() => void session.submitMatches(['A'], false)}>match A</button>
    <button onClick={() => {
      for (const key of ['B', 'C']) mapActions.setFlight({ key, value: { label: key } });
      void session.submitMatches(['A', 'B', 'C', 'D'], false);
    }}>match group</button>
    <output data-testid="comparison-status">{comparison.trajectories.get('A')?.geometry.match.status}</output>
    <output data-testid="detail-key">{session.detailKey}</output>
    <output data-testid="tracking">{String(session.tracking)}</output>
    <output data-testid="complete">{String(progress?.complete)}</output>
    <output data-testid="geometry-status">{geometryStatus}</output>
    <output data-testid="error">{error}</output>
    <output data-testid="catalogue-invalidated">{String(client.getQueryState(flightQueryKeys.catalogue({}))?.isInvalidated)}</output>
    {currentView === 'flights' && session.detailKey && <div style={{ height: 600, position: 'relative' }}>
      <ObservationView backLabel="航班列表" key={session.detailKey} flightKey={session.detailKey} onClose={session.closeFlightDetail} />
    </div>}
  </>;
}
function HarnessHotkeys() {
  const flights = useFlightInspectionStore(store => store.active);
  const routes = useRouteTableInspectionStore(store => store.active);
  const support = useRouteInspectionStore(store => !!store.inspectedRouteId);
  return <FlightHotkeys view="map" flightCatalogue={flights} routeCatalogue={routes && !support} />;
}
createRoot(document.getElementById('root')!).render(<StrictMode>
  <HotkeysProvider appHotkeys={shortcutActions} defaultOptions={hotkeyDefaults}>
  <HarnessHotkeys />
  <QueryClientProvider client={client}><TooltipProvider><WorkbenchLifecycle>
    {new URLSearchParams(location.search).has('route-inspection') ? <RouteInspectionHarness />
      : new URLSearchParams(location.search).has('flight-inspection') ? <FlightInspectionHarness />
      : new URLSearchParams(location.search).has('field-process') ? <FieldProcessHarness />
      : new URLSearchParams(location.search).has('retained') ? <RetainedHarness />
      : new URLSearchParams(location.search).has('filtering') ? <FilteringHarness />
      : new URLSearchParams(location.search).has('route-selection') ? <SelectionMemoryHarness kind="route" />
      : new URLSearchParams(location.search).has('flight-selection') ? <SelectionMemoryHarness kind="flight" />
      : new URLSearchParams(location.search).has('inspection') ? <InspectionHarness />
      : new URLSearchParams(location.search).has('operations') ? <OperationsHarness /> : <Harness />}
  </WorkbenchLifecycle></TooltipProvider></QueryClientProvider>
  </HotkeysProvider>
</StrictMode>);
