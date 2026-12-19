import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { surfaceBrowseActions, useSurfaceBrowseStore } = await import('../src/state/map/useSurfaceBrowseStore.ts');
const { editorActions, useEditorStore } = await import('../src/state/editor/useEditorStore.ts');
const { routeInspectionActions, useRouteInspectionStore } = await import('../src/state/routes/useRouteInspectionStore.ts');
const { navigateTo, useNavigationStore } = await import('../src/state/workbench/useNavigationStore.ts');
const { useMapLayerStore } = await import('../src/state/map/useMapLayerStore.ts');
const { mapActions } = await import('../src/state/map/mapActions.ts');
const { useStatusStore } = await import('../src/state/notifications/useStatusStore.ts');

const { useFlightInspectionStore } = await import('../src/state/flights/useFlightInspectionStore.ts');
const { useRouteTableInspectionStore } = await import('../src/state/routes/useRouteTableInspectionStore.ts');

function reset(t) {
  for (const store of [useSurfaceBrowseStore, useEditorStore, useRouteInspectionStore, useNavigationStore, useMapLayerStore, useStatusStore, useFlightInspectionStore, useRouteTableInspectionStore]) {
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
  surfaceBrowseActions.selectFeature({ value: feature, focus: true });
  surfaceBrowseActions.focusFeature(feature);
  assert.equal(useSurfaceBrowseStore.getState().focusFeatureRequest.seq, 2);
  assert.equal(useSurfaceBrowseStore.getState().detailsOpen, true);
  editorActions.cancelConflict();
  assert.equal(useSurfaceBrowseStore.getState().selected, null);
  assert.equal(useEditorStore.getState().graphConflictVersion, 1);
  assert.equal(useNavigationStore.getState().view, 'routes');
});

test('coverage focus preserves inspected features and clears its overlay on the next selection', t => {
  reset(t);
  const selected = { properties: { id: 'node' } };
  const edge = { properties: { ref: 'A01' } };
  surfaceBrowseActions.selectFeature({ value: selected });
  surfaceBrowseActions.focusFeature(edge, [edge]);
  const focused = useSurfaceBrowseStore.getState();
  assert.equal(focused.selected, selected);
  assert.equal(focused.detailsOpen, true);
  assert.equal(focused.focusFeatureRequest.feature, edge);
  assert.deepEqual(focused.focusedEdges, [edge]);
  surfaceBrowseActions.selectFeature({ value: null });
  assert.deepEqual(useSurfaceBrowseStore.getState().focusedEdges, []);
});

test('coverage is independent of mutually exclusive anomaly and route-flight panels', t => {
  reset(t);
  routeInspectionActions.setPanel({ panel: 'coverageOpen', value: true });
  routeInspectionActions.selectAnomalies(["R"]);
  routeInspectionActions.setPanel({ panel: "anomaliesOpen", value: true });
  assert.equal(useRouteInspectionStore.getState().coverageOpen, true);
  assert.equal(useRouteInspectionStore.getState().anomaliesOpen, true);
  routeInspectionActions.inspectFlights('route-1');
  assert.equal(useRouteInspectionStore.getState().anomaliesOpen, false);
  for (const value of [false, true, false]) {
    routeInspectionActions.setPanel({ panel: 'coverageOpen', value });
    assert.equal(useRouteInspectionStore.getState().inspectedRouteId, 'route-1');
  }
  routeInspectionActions.setPanel({ panel: 'anomaliesOpen', value: true });
  assert.equal(useRouteInspectionStore.getState().inspectedRouteId, null);
  routeInspectionActions.setPanel({ panel: "anomaliesOpen", value: false });
  assert.equal(useRouteInspectionStore.getState().anomaliesOpen, false);
});

test('map focus preserves split-view navigation and uses the shared inspection focus', t => {
  reset(t);
  mapActions.setFlight({ key: 'A', value: { label: 'A', trajectoryVisible: true, pathVisible: true } });
  mapActions.setRoute({ routeId: 'R', value: { label: 'R', visible: true } });
  navigateTo('flights');
  mapActions.focusRoute({ routeId: 'R', preserveView: true });
  assert.equal(useNavigationStore.getState().view, 'flights');
  assert.equal(useRouteTableInspectionStore.getState().focusRequest.key, 'R');
  mapActions.focusRoute({ routeId: 'R' });
  assert.equal(useNavigationStore.getState().view, 'map');
  mapActions.focusFlight({ key: 'A' });
  assert.equal(useNavigationStore.getState().view, 'map');
  assert.equal(useFlightInspectionStore.getState().focusRequest.key, 'A');
});

test('route comparison trajectories stay isolated from flightsLayer and clear on route switch', t => {
  reset(t);
  mapActions.setFlight({ key: 'user-flight', value: { label: 'CA1001', trajectoryVisible: true, pathVisible: true } });
  mapActions.setRoute({ routeId: 'R1', value: { label: 'R1', visible: true } });
  mapActions.setRoute({ routeId: 'R2', value: { label: 'R2', visible: true } });
  mapActions.focusRoute({ routeId: 'R1' });

  routeInspectionActions.selectComparison('R1', ['cmp-1', 'cmp-2']);

  // Comparison trajectories never pollute flightsLayer
  assert.deepEqual([...useMapLayerStore.getState().flightsLayer.entries.keys()], ['user-flight']);
  assert.equal(useRouteInspectionStore.getState().comparisonRouteId, 'R1');
  assert.equal(useRouteInspectionStore.getState().comparisonFlightKeys.length, 2);

  // Switching to another route automatically clears R1 comparison trajectories while keeping user flights intact
  mapActions.focusRoute({ routeId: 'R2' });
  assert.equal(useRouteInspectionStore.getState().comparisonRouteId, null);
  assert.equal(useRouteInspectionStore.getState().comparisonFlightKeys.length, 0);
  assert.deepEqual([...useMapLayerStore.getState().flightsLayer.entries.keys()], ['user-flight']);

  // Removing or clearing routes also clears comparison trajectories
  routeInspectionActions.toggleComparisonFlight('R2', 'cmp-3', []);
  assert.equal(useRouteInspectionStore.getState().comparisonFlightKeys.length, 1);
  mapActions.setRoute({ routeId: 'R2', value: null });
  assert.equal(useRouteInspectionStore.getState().comparisonFlightKeys.length, 0);
});


test('comparison store keeps only selected keys and toggles do not depend on response order', t => {
  reset(t);
  routeInspectionActions.toggleComparisonFlight('R', 'A', []);
  routeInspectionActions.toggleComparisonFlight('R', 'B', []);
  assert.deepEqual(useRouteInspectionStore.getState().comparisonFlightKeys, ['A', 'B']);
  routeInspectionActions.toggleComparisonFlight('R', 'A', []);
  assert.deepEqual(useRouteInspectionStore.getState().comparisonFlightKeys, ['B']);
  routeInspectionActions.toggleComparisonFlight('R', 'B', []);
  assert.equal(useRouteInspectionStore.getState().comparisonRouteId, null);
  assert.equal('comparisonTrajectories' in useRouteInspectionStore.getState(), false);
  assert.equal('routeAnomalyResult' in useRouteInspectionStore.getState(), false);
});


test('surface browsing does not mutate editing state or mark the graph dirty', t => {
  reset(t);
  const before = useEditorStore.getState();
  surfaceBrowseActions.setPanel({ panel: 'topologyOpen', value: true });
  surfaceBrowseActions.setPanel({ panel: 'searchOpen', value: true });
  surfaceBrowseActions.selectFeature({ value: { geometry: { type: 'Point', coordinates: [116, 40] }, properties: { id: '1' } }, focus: true });
  assert.equal(useEditorStore.getState(), before);
  assert.equal(useSurfaceBrowseStore.getState().detailsOpen, true);
  assert.equal(useSurfaceBrowseStore.getState().focusFeatureRequest.seq, 1);
});

test('stand assign box selection automatically queues matched flights without retaining stale keys', async t => {
  const { standAssignActions, useStandAssignStore } = await import('../src/state/flights/useStandAssignStore.ts');
  t.after(() => standAssignActions.close());
  standAssignActions.open();
  standAssignActions.setQueued(['OLD']);
  standAssignActions.setScopedKeys(['F1', 'F2']);
  assert.deepEqual(useStandAssignStore.getState().scopedKeys, ['F1', 'F2']);
  assert.deepEqual([...useStandAssignStore.getState().queuedKeys], ['F1', 'F2']);

  standAssignActions.toggleQueued('F2');
  assert.deepEqual([...useStandAssignStore.getState().queuedKeys], ['F1']);

  standAssignActions.setScopedKeys(['F3']);
  assert.deepEqual(useStandAssignStore.getState().scopedKeys, ['F3']);
  assert.deepEqual([...useStandAssignStore.getState().queuedKeys], ['F3']);
});
