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
  invalidateAfterStandUpdate,
  updateStandsInBatches,
} = await import('../src/api/flightQueries.ts');
const { createConcurrencyLimiter } = await import('../src/lib/async.ts');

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

test('detail cache isolates flights, pages and expanded fields while sharing identical reads', async t => {
  const { client } = setup(t);
  const slow = deferred();
  const calls = [];
  t.mock.method(api, 'detail', async (key, page, expanded) => {
    calls.push([key, page, expanded]);
    if (key === 'A') await slow.promise;
    return { key, page, expanded };
  });
  const a = client.fetchQuery(flightDetailOptions('A'));
  const aAgain = client.fetchQuery(flightDetailOptions('A'));
  const b = await client.fetchQuery(flightDetailOptions('B'));
  await client.fetchQuery(flightDetailOptions('B', 2));
  await client.fetchQuery(flightDetailOptions('B', 1, true));
  slow.resolve();
  await Promise.all([a, aAgain]);
  assert.equal(calls.length, 4);
  assert.deepEqual(client.getQueryData(flightDetailOptions('B').queryKey), b);
});

test('geometry request pool keeps its limit and releases slots after errors and cancellation', async () => {
  const run = createConcurrencyLimiter(2);
  const gate = deferred();
  let active = 0;
  let peak = 0;
  const work = async () => {
    peak = Math.max(peak, ++active);
    await gate.promise;
    active -= 1;
    throw new Error('network');
  };
  const controller = new AbortController();
  const first = run(work);
  const second = run(work);
  const cancelled = run(() => assert.fail('cancelled request started'), controller.signal);
  const last = run(async () => 'recovered');
  controller.abort();
  const results = Promise.allSettled([first, second, cancelled, last]);
  gate.resolve();
  const settled = await results;
  assert.equal(peak, 2);
  assert.equal(settled[2].reason.name, 'AbortError');
  assert.equal(settled[3].value, 'recovered');
});

test('invalidateAfterStandUpdate clears stale matched path from cached geometry', async t => {
  const { client } = setup(t);
  client.setQueryData(flightQueryKeys.geometry('arrival:F1'), {
    flight_key: 'arrival:F1',
    trajectory: { type: 'FeatureCollection', features: [] },
    path: { type: 'FeatureCollection', features: [{ type: 'Feature' }] },
    match: { status: 'success', has_path: true, error: null, error_kind: null, failure_type: null, task_id: null },
  });

  await invalidateAfterStandUpdate(client, ['arrival:F1']);
  const updated = client.getQueryData(flightQueryKeys.geometry('arrival:F1'));
  assert.equal(updated.path, null);
  assert.equal(updated.match.status, 'unmatched');
  assert.equal(updated.match.has_path, false);
});

test('updateStandsInBatches chunks keys and reports partial success on later batch failure', async () => {
  const sent = [];
  const ok = await updateStandsInBatches(['k1', 'k2', 'k3', 'k4', 'k5'], 'A01', 2, async keys => {
    sent.push(keys);
    return { updated: keys.length };
  });
  assert.deepEqual(sent, [['k1', 'k2'], ['k3', 'k4'], ['k5']]);
  assert.equal(ok.updated, 5);
  assert.deepEqual(ok.completedKeys, ['k1', 'k2', 'k3', 'k4', 'k5']);
  assert.equal(ok.failedError, null);

  let attempt = 0;
  const partial = await updateStandsInBatches(['k1', 'k2', 'k3'], 'A01', 2, async keys => {
    attempt += 1;
    if (attempt === 2) throw new Error('batch 2 failed');
    return { updated: keys.length };
  });
  assert.equal(partial.updated, 2);
  assert.deepEqual(partial.completedKeys, ['k1', 'k2']);
  assert.ok(partial.failedError instanceof Error);
});
