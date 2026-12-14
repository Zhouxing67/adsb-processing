import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { QueryClient, QueryObserver } from '@tanstack/react-query';

const { api, ApiError } = await import('../src/api/client.ts');
const { loadMapBatch } = await import('../src/features/map/mapBatch.ts');
const { refreshMatchedFlights, loadFlightEntry, loadFlightEntriesBatch, loadRouteEntry, ensureRouteOnMap } = await import('../src/features/map/mapEntries.ts');
const { updateMatchIssues } = await import('../src/features/flights/matchIssueMutation.ts');
const { flightQueryKeys } = await import('../src/api/flightQueries.ts');
const { routeQueryKeys } = await import('../src/api/routeQueries.ts');
const { workbenchQueryKeys } = await import('../src/api/workbenchQueries.ts');
const { recoveryPage } = await import('../src/features/shared/usePageRecovery.ts');
const { useMapLayerStore } = await import('../src/state/map/useMapLayerStore.ts');
const { routeInspectionActions, useRouteInspectionStore } = await import('../src/state/routes/useRouteInspectionStore.ts');
const { escapeHtml } = await import('../src/features/map/mapFormatting.ts');

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function clientFor(t) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  t.after(() => client.clear());
  return client;
}

test('batch loader preserves partial successes and reports progress across chunks', async () => {
  const progress = [];
  const result = await loadMapBatch({
    items: Array.from({ length: 53 }, (_, index) => index), batchSize: 20,
    signal: new AbortController().signal,
    fetchBatch: async items => items.filter(item => item !== 7).map(value => ({ key: String(value), value })),
    onProgress: done => progress.push(done),
  });
  assert.equal(result.failed, 1);
  assert.deepEqual(progress, [20, 40, 53]);
  assert.deepEqual(result.entries.map(item => item.value), Array.from({ length: 53 }, (_, i) => i).filter(i => i !== 7));
});

test('batch loader reports failed chunks and continues loading later chunks', async () => {
  const failure = new Error('offline chunk');
  const errors = [];
  const progress = [];
  const result = await loadMapBatch({
    items: [1, 2, 3, 4, 5], batchSize: 2, signal: new AbortController().signal,
    fetchBatch: async items => {
      if (items[0] === 3) throw failure;
      return items.map(value => ({ key: String(value), value }));
    },
    onError: error => errors.push(error),
    onProgress: done => progress.push(done),
  });
  assert.deepEqual(result.entries.map(item => item.value), [1, 2, 5]);
  assert.equal(result.failed, 2);
  assert.deepEqual(errors, [failure]);
  assert.deepEqual(progress, [2, 4, 5]);
});

test('cancelled batches stop scheduling and discard in-flight results', async () => {
  const controller = new AbortController();
  let calls = 0;
  const result = await loadMapBatch({
    items: [1, 2, 3, 4], batchSize: 1, signal: controller.signal,
    fetchBatch: async items => { calls += 1; controller.abort(); return items.map(value => ({ key: String(value), value })); },
  });
  assert.equal(calls, 1);
  assert.deepEqual(result.entries, []);
  assert.equal(result.failed, 0);
});

test('map entry loaders share identical reads while keeping each caller visibility settings', async t => {
  const client = clientFor(t);
  t.mock.method(api, 'geometry', async key => ({ flight_id: key, flight_key: key }));
  const [catalogue, overlay] = await Promise.all([
    loadFlightEntry(client, { flight_key: 'A', label: 'catalogue' }),
    loadFlightEntry(client, { flight_key: 'A', pathVisible: false }),
  ]);
  assert.equal(api.geometry.mock.callCount(), 1);
  assert.equal(catalogue.pathVisible, true);
  assert.equal(overlay.pathVisible, false);
  assert.equal(catalogue.label, 'catalogue');
  assert.equal(overlay.label, 'A');
});

test('route ensure skips historical graphs and does not add a route after cancellation', async t => {
  const client = clientFor(t);
  useMapLayerStore.setState(useMapLayerStore.getInitialState(), true);
  t.after(() => useMapLayerStore.setState(useMapLayerStore.getInitialState(), true));
  const controller = new AbortController();
  t.mock.method(api, 'routeGeometry', async () => {
    controller.abort();
    return { route: { movement: 'arrival', stand_ref: 'A', runway_ref: '01' } };
  });
  assert.equal(await ensureRouteOnMap(client, { route_id: 'old', matches_current_graph: false }), false);
  assert.equal(api.routeGeometry.mock.callCount(), 0);
  await assert.rejects(loadRouteEntry(client, { route_id: 'old', matches_current_graph: false }), /历史机场图/);
  await assert.rejects(ensureRouteOnMap(client, { route_id: 'R' }, controller.signal), { name: 'AbortError' });
  assert.equal(useMapLayerStore.getState().routesLayer.entries.size, 0);
});

for (const mode of ['add', 'remove']) test(`${mode} issue mutation refreshes catalogue and retained-detail status without overwriting them`, async t => {
  const client = clientFor(t);
  client.setQueryData(flightQueryKeys.catalogue({}), { items: [] });
  client.setQueryData(flightQueryKeys.detail('A', false), { summary: { is_issue: false } });
  client.setQueryData(routeQueryKeys.library({}), { items: [] });
  const response = { issue_flight_keys: mode === 'add' ? ['A'] : [], inserted: 1, deleted: 1 };
  t.mock.method(api, mode === 'add' ? 'addMatchIssues' : 'removeMatchIssues', async () => response);
  assert.equal(await updateMatchIssues(client, { mode, keys: ['A'], reason: 'review' }), response);
  assert.deepEqual(client.getQueryData(workbenchQueryKeys.issues()).flight_keys, response.issue_flight_keys);
  assert.equal(client.getQueryState(flightQueryKeys.catalogue({})).isInvalidated, true);
  assert.equal(client.getQueryState(flightQueryKeys.detail('A', false)).isInvalidated, true);
  assert.equal(client.getQueryState(routeQueryKeys.library({})).isInvalidated, true);
});

test('page recovery rejects malformed bounds and shared HTML escaping preserves existing semantics', () => {
  const error = value => new ApiError('page', 400, { code: 'page', message: 'page', context: { total_pages: value } });
  assert.equal(recoveryPage(error(0)), 1);
  assert.equal(recoveryPage(error(3)), 3);
  for (const bound of [undefined, null, '', -1, 1.5, 'bad', Infinity]) assert.equal(recoveryPage(error(bound)), null);
  assert.equal(recoveryPage(new Error('offline')), null);
  assert.equal(escapeHtml(`<A & "B">'`), '&lt;A &amp; &quot;B&quot;&gt;&#39;');
});

test('late geometry reads only update Query cache, never restore a cleared comparison selection', async t => {
  const client = clientFor(t);
  useRouteInspectionStore.setState(useRouteInspectionStore.getInitialState(), true);
  t.after(() => useRouteInspectionStore.setState(useRouteInspectionStore.getInitialState(), true));
  const slow = deferred();
  t.mock.method(api, 'geometry', () => slow.promise);
  const { flightGeometryOptions } = await import('../src/api/flightQueries.ts');
  routeInspectionActions.selectComparison('A', ['A1']);
  const read = client.fetchQuery(flightGeometryOptions('A1'));
  routeInspectionActions.inspectFlights('B');
  routeInspectionActions.inspectFlights('A');
  slow.resolve({ flight_id: 'A1', flight_key: 'A1' });
  await read;
  assert.equal(client.getQueryData(flightGeometryOptions('A1').queryKey).flight_key, 'A1');
  assert.equal(useRouteInspectionStore.getState().comparisonRouteId, null);
  assert.deepEqual(useRouteInspectionStore.getState().comparisonFlightKeys, []);
});


test('compact geometry preserves the same flight label as individual reads', async t => {
  const client = clientFor(t);
  t.mock.method(api, 'flightGeometriesBatch', async () => ({ items: [{
    flight_key: 'A', flight_id: 'A', flight_number: 'CA123', trajectory: [], origin: null,
    path_edges: null, match: { status: 'unmatched' },
  }] }));
  const batch = await loadFlightEntriesBatch(client, [{ flight_key: 'A' }], new Map());
  assert.equal(batch[0].value.label, 'CA123');
  const single = await loadFlightEntry(client, { flight_key: 'A' });
  assert.equal(single.label, 'CA123');
  assert.equal(client.getQueryData(flightQueryKeys.geometry('A')).flight_number, 'CA123');
});

test('match completion refreshes only queued observers, in bounded batches, without changing map membership', async t => {
  const client = clientFor(t);
  const keys = Array.from({ length: 301 }, (_, i) => String(i));
  const geometry = flightQueryKeys.geometry;
  for (const key of [...keys, 'skipped', 'inactive']) {
    const queryKey = geometry(key);
    client.setQueryData(queryKey, { flight_key: key, match: { status: 'unmatched' } });
    if (key !== 'inactive') {
      const observer = new QueryObserver(client, { queryKey, enabled: false });
      t.after(observer.subscribe(() => {}));
    }
  }
  const page = flightQueryKeys.inspectionPage(keys);
  client.setQueryData(page, true);
  const batches = [];
  t.mock.method(api, 'flightGeometriesBatch', async ids => {
    batches.push(ids);
    return { items: ids.map(flight_key => ({
      flight_key, flight_id: flight_key, trajectory: [], origin: null, path_edges: null, match: { status: 'success' },
    })) };
  });
  const before = useMapLayerStore.getState().flightsLayer.entries;
  await refreshMatchedFlights(client, [...keys, 'inactive', 'absent', '0'], new AbortController().signal,
    (items, signal) => loadFlightEntriesBatch(client, items, new Map(), signal));
  assert.deepEqual(batches.map(batch => batch.length), [300, 1]);
  assert.deepEqual(batches.flat(), keys);
  assert.equal(client.getQueryState(geometry('inactive')).isInvalidated, true);
  assert.equal(client.getQueryState(geometry('skipped')).isInvalidated, false);
  assert.equal(client.getQueryState(page).isInvalidated, false);
  assert.equal(client.getQueryData(geometry('300')).match.status, 'success');
  assert.equal(useMapLayerStore.getState().flightsLayer.entries, before);
});

test('a delayed compact load does not overwrite newer geometry', async t => {
  const client = clientFor(t);
  const gate = deferred();
  t.mock.method(api, 'flightGeometriesBatch', () => gate.promise);
  const pending = loadFlightEntriesBatch(client, [{ flight_key: 'A' }], new Map());
  const key = flightQueryKeys.geometry('A');
  client.setQueryData(key, { match: { status: 'success' } });
  gate.resolve({ items: [{ flight_key: 'A', flight_id: 'A', trajectory: [], match: { status: 'unmatched' } }] });
  await pending;
  assert.equal(client.getQueryData(key).match.status, 'success');
});
