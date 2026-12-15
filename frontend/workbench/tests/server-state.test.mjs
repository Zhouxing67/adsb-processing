import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { QueryClient } from '@tanstack/react-query';

const { executeGraphCommand } = await import('../src/features/graph-editor/graphCommands.ts');
const { api, ApiError } = await import('../src/api/client.ts');
const { workbenchQueryKeys } = await import('../src/api/workbenchQueries.ts');
const {
  flightDetailOptions,
  flightQueryKeys,
  invalidateAfterFlightFieldUpdate,
  updateStandsInBatches,
} = await import('../src/api/flightQueries.ts');

const deferred = () => {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
};
function setup(t) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  const events = [];
  const effects = {
    status: value => events.push(['status', value]), error: value => events.push(['error', value]),
    unsaved: value => events.push(['unsaved', value]), conflict: () => events.push(['conflict']),
  };
  t.after(() => client.clear());
  client.setQueryData(workbenchQueryKeys.state(), { revision: 4 });
  return { client, effects, events };
}

test('graph commands wait for the refreshed revision and exclude concurrent edits', async t => {
  const { client, effects } = setup(t);
  const read = deferred();
  const posted = [];
  t.mock.method(api, 'state', () => read.promise);
  t.mock.method(api, 'graphCommand', async (path, body) => { posted.push([path, body]); return { message: 'saved' }; });
  const first = executeGraphCommand(client, '/api/undo', {}, true, effects);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(await executeGraphCommand(client, '/api/save', {}, true, effects), null);
  assert.equal(posted.length, 1);
  read.resolve({ revision: 5 });
  await first;
  await executeGraphCommand(client, '/api/save', {}, true, effects);
  assert.deepEqual(posted.map(([, body]) => body.expected_revision), [4, 5]);
});

test('preview confirmation preserves its revision and a 409 cancels selection then refreshes', async t => {
  const { client, effects, events } = setup(t);
  let posted;
  t.mock.method(api, 'state', async () => ({ revision: 6 }));
  t.mock.method(api, 'graphCommand', async (_, body) => {
    posted = body;
    throw new ApiError('conflict', 409);
  });
  assert.equal(await executeGraphCommand(client, '/api/undo', { expected_revision: 3 }, true, effects), null);
  assert.equal(posted.expected_revision, 3);
  assert.ok(events.some(([kind]) => kind === 'conflict'));
  assert.equal(client.getQueryData(workbenchQueryKeys.state()).revision, 6);
});

test('failed post-edit refresh preserves mutation success and the next command reloads revision first', async t => {
  const { client, effects, events } = setup(t);
  let failed = true;
  const revisions = [];
  t.mock.method(api, 'state', async () => {
    if (failed) throw new Error('offline');
    return { revision: 8 };
  });
  t.mock.method(api, 'graphCommand', async (_, body) => { revisions.push(body.expected_revision); return {}; });
  assert.deepEqual(await executeGraphCommand(client, '/api/undo', {}, true, effects), {});
  assert.ok(events.some(([kind, value]) => kind === 'error' && value.includes('offline')));
  failed = false;
  await executeGraphCommand(client, '/api/save', {}, true, effects);
  assert.deepEqual(revisions, [4, 8]);
});

test('detail cache isolates flights and expanded fields while sharing identical reads', async t => {
  const { client } = setup(t);
  const slow = deferred();
  const calls = [];
  t.mock.method(api, 'detail', async (key, expanded) => {
    calls.push([key, expanded]);
    if (key === 'A') await slow.promise;
    return { key, expanded };
  });
  const a = client.fetchQuery(flightDetailOptions('A'));
  const aAgain = client.fetchQuery(flightDetailOptions('A'));
  const b = await client.fetchQuery(flightDetailOptions('B'));
  await client.fetchQuery(flightDetailOptions('B', true));
  slow.resolve();
  await Promise.all([a, aAgain]);
  assert.equal(calls.length, 3);
  assert.deepEqual(client.getQueryData(flightDetailOptions('B').queryKey), b);
});



test('invalidateAfterFlightFieldUpdate clears stale matched path from cached geometry', async t => {
  const { client } = setup(t);
  client.setQueryData(flightQueryKeys.geometry('arrival:F1'), {
    flight_key: 'arrival:F1',
    trajectory: { type: 'FeatureCollection', features: [] },
    path: { type: 'FeatureCollection', features: [{ type: 'Feature' }] },
    match: { status: 'success', has_path: true, error: null, error_kind: null, failure_type: null, task_id: null },
  });

  await invalidateAfterFlightFieldUpdate(client, ['arrival:F1']);
  const updated = client.getQueryData(flightQueryKeys.geometry('arrival:F1'));
  assert.equal(updated.path, null);
  assert.equal(updated.match.status, 'unmatched');
  assert.equal(updated.match.has_path, false);
});

test('updateStandsInBatches chunks keys and reports partial success on later batch failure', async () => {
  const sent = [];
  const ok = await updateStandsInBatches(['k1', 'k2', 'k3', 'k4', 'k5'], 'A01', 2, async keys => {
    sent.push(keys);
    return { updated: keys.length, invalidated_keys: keys };
  });
  assert.deepEqual(sent, [['k1', 'k2'], ['k3', 'k4'], ['k5']]);
  assert.equal(ok.updated, 5);
  assert.deepEqual(ok.completedKeys, ['k1', 'k2', 'k3', 'k4', 'k5']);
  assert.equal(ok.failedError, null);

  let attempt = 0;
  const partial = await updateStandsInBatches(['k1', 'k2', 'k3'], 'A01', 2, async keys => {
    attempt += 1;
    if (attempt === 2) throw new Error('batch 2 failed');
    return { updated: keys.length, invalidated_keys: keys };
  });
  assert.equal(partial.updated, 2);
  assert.deepEqual(partial.invalidatedMatchKeys, ['k1', 'k2']);
  assert.deepEqual(partial.completedKeys, ['k1', 'k2']);
  assert.ok(partial.failedError instanceof Error);
});


test('stand updates invalidate route lists, supporting flights and map geometries while retaining route templates', async t => {
  const { routeQueryKeys } = await import('../src/api/routeQueries.ts');
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  t.after(() => client.clear());
  for (const key of [routeQueryKeys.library({}), flightQueryKeys.catalogue({ route_id: 'R', page: 1 }), routeQueryKeys.geometry('R')]) {
    client.setQueryData(key, { marker: 'route-template' });
  }
  await invalidateAfterFlightFieldUpdate(client, ['A']);
  for (const key of [routeQueryKeys.library({}), flightQueryKeys.catalogue({ route_id: 'R', page: 1 }), routeQueryKeys.geometry('R')]) {
    assert.equal(client.getQueryState(key).isInvalidated, true);
    assert.equal(client.getQueryData(key).marker, 'route-template');
  }
});


for (const status of [409, 500]) test(`cancelled preview ignores late ${status} without global effects`, async t => {
  const { client, effects, events } = setup(t);
  const pending = deferred();
  const controller = new AbortController();
  const stateRead = t.mock.method(api, 'state', async () => ({ revision: 5 }));
  t.mock.method(api, 'graphCommand', async () => {
    await pending.promise;
    throw new ApiError('expired preview', status);
  });
  const request = executeGraphCommand(client, '/api/derive-source-preview', { source_id: 'A' }, false, effects, controller.signal);
  await new Promise(resolve => setImmediate(resolve));
  controller.abort();
  pending.resolve();
  assert.equal(await request, null);
  assert.deepEqual(events, []);
  assert.equal(stateRead.mock.callCount(), 0);
  assert.equal(client.getQueryData(workbenchQueryKeys.state()).revision, 4);
});

test('an active preview conflict still invalidates editing state and refreshes revision', async t => {
  const { client, effects, events } = setup(t);
  t.mock.method(api, 'state', async () => ({ revision: 5 }));
  t.mock.method(api, 'graphCommand', async () => { throw new ApiError('changed graph', 409); });
  await executeGraphCommand(client, '/api/derive-source-preview', { source_id: 'A' }, false, effects, new AbortController().signal);
  assert.ok(events.some(([kind]) => kind === 'conflict'));
  assert.equal(client.getQueryData(workbenchQueryKeys.state()).revision, 5);
});


test('cancelling a preview waiting on shared state settles without cancelling that query', { timeout: 2000 }, async t => {
  const { client, effects, events } = setup(t);
  await client.invalidateQueries({ queryKey: workbenchQueryKeys.state(), refetchType: 'none' });
  const read = deferred();
  const started = deferred();
  t.mock.method(api, 'state', () => { started.resolve(); return read.promise; });
  const post = t.mock.method(api, 'graphCommand', async () => ({}));
  const controller = new AbortController();
  const request = executeGraphCommand(client, '/api/derive-source-preview', { source_id: 'A' }, false, effects, controller.signal);
  await started.promise;
  controller.abort();
  assert.equal(await request, null);
  assert.deepEqual(events, []);
  assert.equal(post.mock.callCount(), 0);
  read.resolve({ revision: 5 });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(client.getQueryData(workbenchQueryKeys.state()).revision, 5);
});
