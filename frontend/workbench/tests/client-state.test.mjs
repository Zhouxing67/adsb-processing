import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { editorActions, useEditorStore } = await import('../src/state/editor/useEditorStore.ts');
const { routeInspectionActions, useRouteInspectionStore } = await import('../src/state/routes/useRouteInspectionStore.ts');
const { navigateTo, useNavigationStore } = await import('../src/state/workbench/useNavigationStore.ts');
const { useMapLayerStore } = await import('../src/state/map/useMapLayerStore.ts');
const { mapActions } = await import('../src/state/map/mapActions.ts');
const { useStatusStore } = await import('../src/state/notifications/useStatusStore.ts');
const { registerPageStepper, stepPage } = await import('../src/state/workbench/pageNavigation.ts');

function reset(t) {
  for (const store of [useEditorStore, useRouteInspectionStore, useNavigationStore, useMapLayerStore, useStatusStore]) {
    store.setState(store.getInitialState(), true);
    t.after(() => store.setState(store.getInitialState(), true));
  }
}

test('navigation and route inspection do not update editor state; selection keeps focus sequencing', t => {
  reset(t);
  const initialEditor = useEditorStore.getState();
  navigateTo('routes');
  routeInspectionActions.setPanel({ panel: 'coverageOpen', value: true });
  assert.equal(useEditorStore.getState(), initialEditor);
  const feature = { geometry: { type: 'Point', coordinates: [116, 40] }, properties: { id: '1' } };
  editorActions.selectFeature({ value: feature, focus: true });
  editorActions.focusFeature(feature);
  assert.equal(useEditorStore.getState().focusFeatureRequest.seq, 2);
  assert.equal(useEditorStore.getState().detailsOpen, true);
  editorActions.cancelConflict();
  assert.equal(useEditorStore.getState().selected, null);
  assert.equal(useEditorStore.getState().graphConflictVersion, 1);
  assert.equal(useNavigationStore.getState().view, 'routes');
});

test('coverage, anomalies and route-flight inspection remain mutually exclusive', t => {
  reset(t);
  routeInspectionActions.setPanel({ panel: 'coverageOpen', value: true });
  routeInspectionActions.setAnomalies({ result: { items: [] }, open: true });
  assert.equal(useRouteInspectionStore.getState().coverageOpen, false);
  assert.equal(useRouteInspectionStore.getState().anomaliesOpen, true);
  routeInspectionActions.inspectFlights('route-1');
  assert.equal(useRouteInspectionStore.getState().anomaliesOpen, false);
  routeInspectionActions.setPanel({ panel: 'coverageOpen', value: true });
  assert.equal(useRouteInspectionStore.getState().inspectedRouteId, null);
  routeInspectionActions.setAnomalies({ result: null });
  assert.equal(useRouteInspectionStore.getState().anomaliesOpen, false);
});

test('map focus preserves split-view navigation and reuses collection focus transitions', t => {
  reset(t);
  mapActions.setFlight({ key: 'A', value: { geometry: {}, label: 'A', trajectoryVisible: true, pathVisible: true } });
  mapActions.setRoute({ routeId: 'R', value: { geometry: {}, label: 'R', visible: true } });
  navigateTo('flights');
  mapActions.focusRoute({ routeId: 'R', preserveView: true });
  assert.equal(useNavigationStore.getState().view, 'flights');
  assert.equal(useMapLayerStore.getState().routesLayer.focusRequest.key, 'R');
  mapActions.focusRoute({ routeId: 'R' });
  assert.equal(useNavigationStore.getState().view, 'map');
  mapActions.focusFlight({ key: 'A' });
  assert.equal(useNavigationStore.getState().view, 'map');
  assert.equal(useMapLayerStore.getState().flightsLayer.focusRequest.key, 'A');
});

test('an older page-step registration cannot remove the current handler', async () => {
  const calls = [];
  const oldCleanup = registerPageStepper('flights', async delta => { calls.push(['old', delta]); });
  const currentCleanup = registerPageStepper('flights', async delta => { calls.push(['current', delta]); });
  oldCleanup();
  await stepPage('flights', 1);
  currentCleanup();
  await stepPage('flights', -1);
  assert.deepEqual(calls, [['current', 1]]);
});

test('route comparison trajectories stay isolated from flightsLayer and clear on route switch', t => {
  reset(t);
  mapActions.setFlight({ key: 'user-flight', value: { geometry: {}, label: 'CA1001', trajectoryVisible: true, pathVisible: true } });
  mapActions.setRoute({ routeId: 'R1', value: { geometry: {}, label: 'R1', visible: true } });
  mapActions.setRoute({ routeId: 'R2', value: { geometry: {}, label: 'R2', visible: true } });
  mapActions.isolateRoute({ routeId: 'R1' });

  routeInspectionActions.setComparisonTrajectories({
    routeId: 'R1',
    entries: [
      { flightKey: 'cmp-1', label: 'HU7679', geometry: {} },
      { flightKey: 'cmp-2', label: 'HU7185', geometry: {} },
    ],
  });

  // Comparison trajectories never pollute flightsLayer
  assert.deepEqual([...useMapLayerStore.getState().flightsLayer.entries.keys()], ['user-flight']);
  assert.equal(useRouteInspectionStore.getState().comparisonRouteId, 'R1');
  assert.equal(useRouteInspectionStore.getState().comparisonTrajectories.size, 2);

  // Switching to another route automatically clears R1 comparison trajectories while keeping user flights intact
  mapActions.isolateRoute({ routeId: 'R2' });
  assert.equal(useRouteInspectionStore.getState().comparisonRouteId, null);
  assert.equal(useRouteInspectionStore.getState().comparisonTrajectories.size, 0);
  assert.deepEqual([...useMapLayerStore.getState().flightsLayer.entries.keys()], ['user-flight']);

  // Removing or clearing routes also clears comparison trajectories
  routeInspectionActions.toggleComparisonTrajectory({
    routeId: 'R2',
    entry: { flightKey: 'cmp-3', label: 'CA1813', geometry: {} },
  });
  assert.equal(useRouteInspectionStore.getState().comparisonTrajectories.size, 1);
  mapActions.setRoute({ routeId: 'R2', value: null });
  assert.equal(useRouteInspectionStore.getState().comparisonTrajectories.size, 0);
});

test('invalidateFlightMatches clears stale matched path while preserving raw trajectory', () => {
  mapActions.clearFlights();
  const rawFlight = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'LineString', coordinates: [[116.5, 40.0], [116.51, 40.0]] }, properties: {} }] };
  const matchedPath = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'LineString', coordinates: [[116.5, 40.0], [116.51, 40.0]] }, properties: {} }] };
  mapActions.setFlight({
    key: 'arrival:F1',
    value: {
      label: 'F1',
      trajectoryVisible: true,
      pathVisible: true,
      geometry: {
        flight_key: 'arrival:F1',
        flight_id: 'F1',
        flight: rawFlight,
        path: matchedPath,
        match: { status: 'success', has_path: true, error: null, error_kind: null, failure_type: null, task_id: 't1', config: {}, elapsed_seconds: 0.1, flight_key: 'arrival:F1', graph_id: 'g1', updated_at: null },
      },
    },
  });

  mapActions.invalidateFlightMatches({ flightKeys: ['arrival:F1'] });
  const updated = useMapLayerStore.getState().flightsLayer.entries.get('arrival:F1');
  assert.ok(updated);
  assert.equal(updated.geometry.flight, rawFlight);
  assert.equal(updated.geometry.path, null);
  assert.equal(updated.geometry.match.status, 'unmatched');
  assert.equal(updated.geometry.match.has_path, false);
  assert.equal(updated.trajectoryVisible, true);
});
