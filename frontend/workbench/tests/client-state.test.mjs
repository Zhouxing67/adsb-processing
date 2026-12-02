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
  assert.equal(useNavigationStore.getState().view, 'route-map');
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
