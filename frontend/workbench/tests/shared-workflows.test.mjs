import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { QueryClient } from '@tanstack/react-query';

const { api, ApiError } = await import('../src/api/client.ts');
const { createPageStepCoordinator, loadMapBatch } = await import('../src/features/map/mapBatch.ts');
const { loadFlightEntry, loadRouteEntry, ensureRouteOnMap } = await import('../src/features/map/mapEntries.ts');
const { updateMatchIssues } = await import('../src/features/flights/matchIssueMutation.ts');
const { flightQueryKeys } = await import('../src/features/flights/flightQueries.ts');
const { routeQueryKeys } = await import('../src/features/routes/routeQueries.ts');
const { toggleSingleComparisonFlight } = await import('../src/features/routes/useRouteComparisonOverlay.ts');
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

test('batch loader processes more than 50 items, limits concurrency and retains partial successes in order', async () => {
  let active = 0;
  let peak = 0;
  const result = await loadMapBatch({
    items: Array.from({ length: 53 }, (_, index) => index), concurrency: 5, signal: new AbortController().signal,
    getKey: String,
    fetchEntry: async item => {
      peak = Math.max(peak, ++active);
      await new Promise(resolve => setImmediate(resolve));
      active -= 1;
      if (item === 7) throw new Error('one missing route');
      return item;
    },
  });
  assert.equal(peak, 5);
  assert.equal(result.failed, 1);
  assert.equal(result.entries.length, 52);
  assert.deepEqual(result.entries.map(item => item.value), Array.from({ length: 53 }, (_, i) => i).filter(i => i !== 7));
});

test('cancelled batches stop scheduling and cannot commit successful in-flight results', async () => {
  const controller = new AbortController();
  let calls = 0;
  const result = await loadMapBatch({
    items: [1, 2, 3, 4], concurrency: 1, signal: controller.signal, getKey: String,
    fetchEntry: async item => { calls += 1; controller.abort(); return item; },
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

for (const mode of ['add', 'remove']) test(`${mode} issue mutation updates the issue cache and invalidates both dependent catalogues`, async t => {
  const client = clientFor(t);
  client.setQueryData(flightQueryKeys.catalogue({}), { items: [] });
  client.setQueryData(routeQueryKeys.library({}), { items: [] });
  const response = { issue_flight_keys: mode === 'add' ? ['A'] : [], inserted: 1, deleted: 1 };
  t.mock.method(api, mode === 'add' ? 'addMatchIssues' : 'removeMatchIssues', async () => response);
  assert.equal(await updateMatchIssues(client, { mode, keys: ['A'], reason: 'review' }), response);
  assert.deepEqual(client.getQueryData(workbenchQueryKeys.issues()).flight_keys, response.issue_flight_keys);
  assert.equal(client.getQueryState(flightQueryKeys.catalogue({})).isInvalidated, true);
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

test('single comparison toggle ignores stale route responses including A->B->A and preserves concurrent reverse-order adds', async t => {
  const client = clientFor(t);
  useRouteInspectionStore.setState(useRouteInspectionStore.getInitialState(), true);
  t.after(() => useRouteInspectionStore.setState(useRouteInspectionStore.getInitialState(), true));

  const pending = new Map();
  t.mock.method(api, 'geometry', async key => {
    if (!pending.has(key)) pending.set(key, deferred());
    return pending.get(key).promise;
  });

  // 1) Start flight A1 on route A, switch to route B and add B1, then resolve A1 last
  routeInspectionActions.inspectFlights('route-A');
  const pA1 = toggleSingleComparisonFlight(client, 'route-A', { flight_key: 'A1', flight_id: 'A1', flight_number: 'CA1' });
  routeInspectionActions.inspectFlights('route-B');
  const pB1 = toggleSingleComparisonFlight(client, 'route-B', { flight_key: 'B1', flight_id: 'B1', flight_number: 'CA2' });
  pending.get('B1').resolve({ flight_id: 'B1', flight_key: 'B1' });
  await pB1;
  pending.get('A1').resolve({ flight_id: 'A1', flight_key: 'A1' });
  assert.equal(await pA1, false);
  assert.equal(useRouteInspectionStore.getState().comparisonRouteId, 'route-B');
  assert.deepEqual([...useRouteInspectionStore.getState().comparisonTrajectories.keys()], ['B1']);

  // 2) A -> B -> A: late response from first visit to A must not apply after returning to A
  routeInspectionActions.inspectFlights('route-A');
  const pA2 = toggleSingleComparisonFlight(client, 'route-A', { flight_key: 'A2', flight_id: 'A2', flight_number: 'CA3' });
  routeInspectionActions.inspectFlights('route-B');
  routeInspectionActions.inspectFlights('route-A');
  pending.get('A2').resolve({ flight_id: 'A2', flight_key: 'A2' });
  assert.equal(await pA2, false);
  assert.equal(useRouteInspectionStore.getState().comparisonTrajectories.size, 0);

  // 3) Concurrent toggles on same route resolving in reverse order keep both with deterministic click-order slots
  const pX = toggleSingleComparisonFlight(client, 'route-A', { flight_key: 'X', flight_id: 'X', flight_number: 'FX' });
  const pY = toggleSingleComparisonFlight(client, 'route-A', { flight_key: 'Y', flight_id: 'Y', flight_number: 'FY' });
  pending.get('Y').resolve({ flight_id: 'Y', flight_key: 'Y' });
  await pY;
  pending.get('X').resolve({ flight_id: 'X', flight_key: 'X' });
  await pX;
  const trajectories = useRouteInspectionStore.getState().comparisonTrajectories;
  assert.deepEqual([...trajectories.keys()].sort(), ['X', 'Y']);
  assert.equal(trajectories.get('X').slot, 0);
  assert.equal(trajectories.get('Y').slot, 1);

  // 4) Toggle on then immediately cancel before response: late response does not re-add it
  const pZ = toggleSingleComparisonFlight(client, 'route-A', { flight_key: 'Z', flight_id: 'Z', flight_number: 'FZ' });
  await toggleSingleComparisonFlight(client, 'route-A', { flight_key: 'Z', flight_id: 'Z', flight_number: 'FZ' });
  pending.get('Z').resolve({ flight_id: 'Z', flight_key: 'Z' });
  assert.equal(await pZ, false);
  assert.equal(useRouteInspectionStore.getState().comparisonTrajectories.has('Z'), false);

  // 5) Failed fetch rolls back pending desired slot
  const pFail = toggleSingleComparisonFlight(client, 'route-A', { flight_key: 'ERR', flight_id: 'ERR', flight_number: 'FE' });
  pending.get('ERR').reject(new Error('network error'));
  assert.equal(await pFail, false);
  assert.equal(useRouteInspectionStore.getState().comparisonDesiredSlots.has('ERR'), false);
});

test('page step coordinator drops stale page and map commits when filter scope changes mid-flight', async () => {
  const coordinator = createPageStepCoordinator();
  coordinator.setScope('status=candidate');

  const pageFetch = deferred();
  const committedPages = [];
  const committedItems = [];

  const stepPromise = coordinator.run(
    2,
    async () => pageFetch.promise,
    async (result, _signal, isCurrent) => {
      if (!isCurrent()) return;
      committedPages.push(result.page);
      committedItems.push(result.items);
    },
  );

  // User changes filter before page 2 finishes fetching
  coordinator.setScope('status=rejected');
  pageFetch.resolve({ page: 2, items: ['stale-route'] });

  assert.equal(await stepPromise, false);
  assert.deepEqual(committedPages, []);
  assert.deepEqual(committedItems, []);

  // A new step under the new scope commits cleanly
  const ok = await coordinator.run(
    2,
    async () => ({ page: 2, items: ['fresh-route'] }),
    async (result, _signal, isCurrent) => {
      if (!isCurrent()) return;
      committedPages.push(result.page);
      committedItems.push(result.items);
    },
  );
  assert.equal(ok, true);
  assert.deepEqual(committedPages, [2]);
  assert.deepEqual(committedItems, [['fresh-route']]);
});
