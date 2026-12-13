import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { QueryClient, QueryObserver } from '@tanstack/react-query';
const { executeFlightFieldUpdate, FlightFieldUpdateFailure } = await import('../src/features/flights/flightFieldUpdateProcess.ts');

function setup(t, label = '机位') {
  const client = new QueryClient();
  t.after(() => client.clear());
  const events = [];
  const definition = {
    label, normalize: value => value?.trim() || null,
    updateOne: async (key, value) => events.push(['write', key, value]),
    updateMany: async (keys, value) => { events.push(['write-many', keys, value]); return { updated: keys.length, completedKeys: keys, failedError: null }; },
    refresh: async (_client, keys) => events.push(['refresh', keys]),
  };
  return { client, events, definition };
}

test('single field updates snapshot UI before writing and commit it before refreshing', async t => {
  const { client, events, definition } = setup(t);
  const result = await executeFlightFieldUpdate(client, definition, { mode: 'single', keys: ['A'], value: ' 009 ' }, {
    prepare: request => { events.push(['prepare', request.keys]); return result => events.push(['retain', result.completedKeys]); },
  });
  assert.deepEqual(events, [['prepare', ['A']], ['write', 'A', '009'], ['retain', ['A']], ['refresh', ['A']]]);
  assert.deepEqual(result, { updated: 1, completedKeys: ['A'], failedKeys: [], refreshError: null });
});

test('failed writes do not retain rows, mutate selection or refresh related data', async t => {
  const { client, events, definition } = setup(t);
  definition.updateOne = async () => { throw new Error('database failed'); };
  await assert.rejects(executeFlightFieldUpdate(client, definition, { mode: 'single', keys: ['A'], value: null }, {
    prepare: () => () => events.push(['retain']), onPartialFailure: () => events.push(['remove-selection']),
  }), error => {
    assert.ok(error instanceof FlightFieldUpdateFailure);
    assert.equal(error.message, 'database failed');
    assert.deepEqual(error.result, { updated: 0, completedKeys: [], failedKeys: ['A'], refreshError: null });
    return true;
  });
  assert.deepEqual(events, []);
});

test('partial batches commit and refresh successful keys and expose only failed keys for retry', async t => {
  const { client, events, definition } = setup(t);
  definition.updateMany = async keys => {
    events.push(['batch', keys]);
    return { updated: 1, completedKeys: ['A'], failedError: new Error('second batch failed') };
  };
  let failure;
  try {
    await executeFlightFieldUpdate(client, definition, { mode: 'batch', keys: ['A', 'B', 'A'], value: '010' }, {
      prepare: () => result => events.push(['commit', result.completedKeys]),
      onPartialFailure: result => events.push(['remove-selection', result.completedKeys]),
    });
  } catch (error) { failure = error; }
  assert.ok(failure instanceof FlightFieldUpdateFailure);
  assert.deepEqual(failure.result.failedKeys, ['B']);
  assert.match(failure.message, /已更新 1 条航班机位/);
  assert.deepEqual(events, [['batch', ['A', 'B']], ['commit', ['A']], ['remove-selection', ['A']], ['refresh', ['A']]]);
  definition.updateMany = async keys => { events.push(['retry', keys]); return { updated: keys.length, completedKeys: keys, failedError: null }; };
  await executeFlightFieldUpdate(client, definition, { mode: 'batch', keys: failure.result.failedKeys, value: '010' });
  assert.deepEqual(events.at(-2), ['retry', ['B']]);
});

test('post-commit refresh failure remains a saved result rather than a repeatable write failure', async t => {
  const { client, events, definition } = setup(t);
  definition.refresh = async () => { throw new Error('offline'); };
  const result = await executeFlightFieldUpdate(client, definition, { mode: 'single', keys: ['A'], value: '' });
  assert.equal(result.updated, 1);
  assert.equal(result.refreshError.message, 'offline');
  assert.deepEqual(events, [['write', 'A', null]]);
});

test('UI effect failure still refreshes committed values and an empty selection never writes', async t => {
  const { client, events, definition } = setup(t);
  const result = await executeFlightFieldUpdate(client, definition, { mode: 'single', keys: ['A'], value: '009' }, {
    prepare: () => () => { throw new Error('presentation failed'); },
  });
  assert.equal(result.refreshError.message, 'presentation failed');
  assert.deepEqual(events.at(-1), ['refresh', ['A']]);
  await assert.rejects(executeFlightFieldUpdate(client, definition, { mode: 'batch', keys: [], value: '009' }));
  assert.equal(events.length, 2);
});

test('a runway adapter uses the same lifecycle without stand endpoints or stand-specific effects', async t => {
  const { client, events, definition } = setup(t, '跑道');
  const result = await executeFlightFieldUpdate(client, definition, { mode: 'batch', keys: ['A', 'B'], value: ' 36R ' });
  assert.deepEqual(events, [['write-many', ['A', 'B'], '36R'], ['refresh', ['A', 'B']]]);
  assert.equal(result.updated, 2);
});


test('real Query refresh errors reach the process after the write has committed', async t => {
  const { invalidateAfterFlightFieldUpdate } = await import('../src/api/flightQueries.ts');
  const { routeQueryKeys } = await import('../src/api/routeQueries.ts');
  const { client, events, definition } = setup(t);
  const queryKey = routeQueryKeys.library({});
  client.setQueryData(queryKey, { items: [] });
  const observer = new QueryObserver(client, { queryKey, staleTime: Infinity, retry: false,
    queryFn: async () => { throw new Error('route unavailable'); },
  });
  const unsubscribe = observer.subscribe(() => {});
  t.after(unsubscribe);
  definition.refresh = invalidateAfterFlightFieldUpdate;
  const result = await executeFlightFieldUpdate(client, definition, { mode: 'single', keys: ['A'], value: '009' });
  assert.equal(result.updated, 1);
  assert.equal(result.refreshError.message, 'route unavailable');
  assert.deepEqual(events, [['write', 'A', '009']]);
});


test('partial write failure retains the successful keys and the refresh failure together', async t => {
  const { client, definition } = setup(t);
  const refreshError = new Error('refresh unavailable');
  definition.updateMany = async () => ({ updated: 1, completedKeys: ['A'], failedError: new Error('write unavailable') });
  definition.refresh = async () => { throw refreshError; };
  await assert.rejects(executeFlightFieldUpdate(client, definition, { mode: 'batch', keys: ['A', 'B'], value: '009' }), error => {
    assert.ok(error instanceof FlightFieldUpdateFailure);
    assert.deepEqual(error.result.completedKeys, ['A']);
    assert.deepEqual(error.result.failedKeys, ['B']);
    assert.equal(error.result.refreshError, refreshError);
    return true;
  });
});

test('runwayFieldUpdate normalizes codes and extractGraphRunwayOptions splits bidirectional runways per graph', async () => {
  const { runwayFieldUpdate } = await import('../src/features/flights/flightFieldUpdates.ts');
  const { extractGraphRunwayOptions } = await import('../src/domain/features.ts');
  const { updateRunwaysInBatches } = await import('../src/api/flightQueries.ts');

  assert.equal(runwayFieldUpdate.label, '跑道');
  assert.equal(runwayFieldUpdate.normalize(' 18l '), '18L');
  assert.equal(runwayFieldUpdate.normalize('   '), null);
  assert.equal(runwayFieldUpdate.normalize(null), null);

  const zbaaEdges = [
    { geometry: { type: 'LineString' }, properties: { aeroway: 'runway', ref: '01/19' } },
    { geometry: { type: 'LineString' }, properties: { aeroway: 'runway', ref: '18L / 36R' } },
    { geometry: { type: 'LineString' }, properties: { aeroway: 'runway', ref: '01/19' } },
    { geometry: { type: 'LineString' }, properties: { aeroway: 'taxiway', ref: 'T1' } },
  ];
  assert.deepEqual(extractGraphRunwayOptions(zbaaEdges), ['01', '18L', '19', '36R']);

  const zspdEdges = [
    { geometry: { type: 'LineString' }, properties: { aeroway: 'runway', ref: '17L/35R' } },
  ];
  assert.deepEqual(extractGraphRunwayOptions(zspdEdges), ['17L', '35R']);

  const submitted = [];
  const batchResult = await updateRunwaysInBatches(['A', 'B', 'C'], '19', 2, async (keys, runway) => {
    submitted.push([keys, runway]);
    return { updated: keys.length };
  });
  assert.deepEqual(submitted, [[['A', 'B'], '19'], [['C'], '19']]);
  assert.deepEqual(batchResult, { updated: 3, completedKeys: ['A', 'B', 'C'], failedError: null });
});

test('readCachedFlightRunways and syncCachedFlightRunways distinguish unloaded vs empty and keep inactive caches fresh', async t => {
  const { flightQueryKeys, readCachedFlightRunways, syncCachedFlightRunways } = await import('../src/api/flightQueries.ts');
  const client = new QueryClient();
  t.after(() => client.clear());

  client.setQueryData(flightQueryKeys.catalogue({ page: 1 }), {
    items: [
      { flight_key: 'A', runway: '01' },
      { flight_key: 'B', runway: null },
    ],
  });
  const before = readCachedFlightRunways(client, ['A', 'B', 'C']);
  assert.equal(before.get('A'), '01');
  assert.equal(before.get('B'), null);
  assert.equal(before.has('C'), false);

  syncCachedFlightRunways(client, ['A', 'B'], '19');
  const after = readCachedFlightRunways(client, ['A', 'B', 'C']);
  assert.equal(after.get('A'), '19');
  assert.equal(after.get('B'), '19');
  assert.equal(after.has('C'), false);
});
