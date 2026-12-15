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
    updateMany: async (keys, value) => { events.push(['write-many', keys, value]); return { updated: keys.length, completedKeys: keys, invalidatedMatchKeys: keys, failedError: null }; },
    refresh: async (_client, keys) => events.push(['refresh', keys]),
  };
  return { client, events, definition };
}

test('single field updates snapshot UI before writing and commit it before refreshing', async t => {
  const { client, events, definition } = setup(t);
  const result = await executeFlightFieldUpdate(client, definition, { mode: 'single', keys: ['A'], value: ' 009 ' }, {
    prepare: request => { events.push(['prepare', request.keys]); return result => events.push(['retain', result.completedKeys]); },
  });
  assert.deepEqual(events, [['prepare', ['A']], ['write-many', ['A'], '009'], ['retain', ['A']], ['refresh', ['A']]]);
  assert.deepEqual(result, { updated: 1, completedKeys: ['A'], failedKeys: [], refreshError: null });
});

test('failed writes do not retain rows, mutate selection or refresh related data', async t => {
  const { client, events, definition } = setup(t);
  definition.updateMany = async () => ({ updated: 0, completedKeys: [], invalidatedMatchKeys: [], failedError: new Error('database failed') });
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
    return { updated: 1, completedKeys: ['A'], invalidatedMatchKeys: ['A'], failedError: new Error('second batch failed') };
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
  assert.match(failure.message, /已更新 1 架次航班机位/);
  assert.deepEqual(events, [['batch', ['A', 'B']], ['commit', ['A']], ['remove-selection', ['A']], ['refresh', ['A']]]);
  definition.updateMany = async keys => { events.push(['retry', keys]); return { updated: keys.length, completedKeys: keys, invalidatedMatchKeys: keys, failedError: null }; };
  await executeFlightFieldUpdate(client, definition, { mode: 'batch', keys: failure.result.failedKeys, value: '010' });
  assert.deepEqual(events.at(-2), ['retry', ['B']]);
});

test('post-commit refresh failure remains a saved result rather than a repeatable write failure', async t => {
  const { client, events, definition } = setup(t);
  definition.refresh = async () => { throw new Error('offline'); };
  const result = await executeFlightFieldUpdate(client, definition, { mode: 'single', keys: ['A'], value: '' });
  assert.equal(result.updated, 1);
  assert.equal(result.refreshError.message, 'offline');
  assert.deepEqual(events, [['write-many', ['A'], null]]);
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
  assert.deepEqual(events, [['write-many', ['A'], '009']]);
});


test('partial write failure retains the successful keys and the refresh failure together', async t => {
  const { client, definition } = setup(t);
  const refreshError = new Error('refresh unavailable');
  definition.updateMany = async () => ({ updated: 1, completedKeys: ['A'], invalidatedMatchKeys: ['A'], failedError: new Error('write unavailable') });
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
    return { updated: keys.length, invalidated_keys: keys };
  });
  assert.deepEqual(submitted, [[['A', 'B'], '19'], [['C'], '19']]);
  assert.deepEqual(batchResult, {
    updated: 3,
    completedKeys: ['A', 'B', 'C'],
    failedError: null,
    invalidatedMatchKeys: ['A', 'B', 'C'],
  });

  // Partial no-op chunk must NOT optimistically clear cached matches for unchanged flights
  const mixedResult = await updateRunwaysInBatches(['A', 'B'], '19', 2, async () => ({ updated: 1, invalidated_keys: ['B'] }));
  assert.deepEqual(mixedResult, {
    updated: 1,
    completedKeys: ['A', 'B'],
    failedError: null,
    invalidatedMatchKeys: ['B'],
  });
});

test('invalidateAfterFlightFieldUpdate selectively clears invalidated matches while preserving kept paths', async t => {
  const { flightQueryKeys, invalidateAfterFlightFieldUpdate } = await import('../src/api/flightQueries.ts');
  const client = new QueryClient();
  t.after(() => client.clear());
  const sample = key => ({
    flight_key: key,
    flight_id: key,
    flight: { type: 'FeatureCollection', features: [] },
    path: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'LineString', coordinates: [] }, properties: {} }] },
    match: {
      flight_key: key, graph_id: 'g1', config: {}, status: 'success',
      error: null, error_kind: null, failure_type: null, diagnostics: null,
      elapsed_seconds: 0.1, updated_at: '2026-01-01T00:00:00Z', has_path: true,
    },
  });
  client.setQueryData(flightQueryKeys.geometry('A'), sample('A'));
  client.setQueryData(flightQueryKeys.geometry('B'), sample('B'));

  await invalidateAfterFlightFieldUpdate(client, ['A', 'B'], { invalidatedMatchKeys: ['B'] });

  const geomA = client.getQueryData(flightQueryKeys.geometry('A'));
  const geomB = client.getQueryData(flightQueryKeys.geometry('B'));
  assert.ok(geomA.path !== null && geomA.match.status === 'success');
  assert.equal(geomB.path, null);
  assert.equal(geomB.match.status, 'unmatched');
  assert.equal(geomB.match.has_path, false);
});

test('executeODBackfill syncs cache strictly from backend invalidated_keys and preserves kept/skipped paths', async t => {
  const { flightQueryKeys } = await import('../src/api/flightQueries.ts');
  const { executeODBackfill } = await import('../src/features/flights/odBackfillProcess.ts');
  const client = new QueryClient();
  t.after(() => client.clear());
  const sample = key => ({
    flight_key: key,
    flight_id: key,
    flight: { type: 'FeatureCollection', features: [] },
    path: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'LineString', coordinates: [] }, properties: {} }] },
    match: {
      flight_key: key, graph_id: 'g1', config: {}, status: 'success',
      error: null, error_kind: null, failure_type: null, diagnostics: null,
      elapsed_seconds: 0.1, updated_at: '2026-01-01T00:00:00Z', has_path: true,
    },
  });
  for (const key of ['A', 'B', 'C']) client.setQueryData(flightQueryKeys.geometry(key), sample(key));

  const outcome = await executeODBackfill(
    client,
    {
      field: 'both',
      targets: [
        { flight_key: 'A', token: 'tA' },
        { flight_key: 'B', token: 'tB' },
        { flight_key: 'C', token: 'tC' },
      ],
    },
    async () => ({
      updated: 2,
      preserved: 1,
      invalidated: 1,
      skipped: 1,
      invalidated_keys: ['B'],
    }),
  );

  assert.equal(outcome.updated, 2);
  assert.deepEqual(outcome.invalidatedKeys, ['B']);
  assert.equal(outcome.refreshError, null);
  assert.ok(client.getQueryData(flightQueryKeys.geometry('A')).path !== null);
  assert.equal(client.getQueryData(flightQueryKeys.geometry('B')).path, null);
  assert.equal(client.getQueryData(flightQueryKeys.geometry('B')).match.status, 'unmatched');
  assert.ok(client.getQueryData(flightQueryKeys.geometry('C')).path !== null);
});

test('executeODBackfill refreshes stale OD snapshots on all-skipped without clearing cached paths', async t => {
  const { flightQueryKeys } = await import('../src/api/flightQueries.ts');
  const { executeODBackfill } = await import('../src/features/flights/odBackfillProcess.ts');
  const client = new QueryClient();
  t.after(() => client.clear());
  const odKey = [...flightQueryKeys.od(), 'A'];
  client.setQueryData(odKey, { flight_key: 'A', token: 'stale' });
  client.setQueryData(flightQueryKeys.geometry('A'), {
    flight_key: 'A',
    flight_id: 'A',
    flight: { type: 'FeatureCollection', features: [] },
    path: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'LineString', coordinates: [] }, properties: {} }] },
    match: { status: 'success', has_path: true },
  });

  const outcome = await executeODBackfill(
    client,
    { field: 'stand', targets: [{ flight_key: 'A', token: 'stale' }] },
    async () => ({
      updated: 0,
      preserved: 0,
      invalidated: 0,
      skipped: 1,
      invalidated_keys: [],
    }),
  );

  assert.equal(outcome.updated, 0);
  assert.equal(outcome.skipped, 1);
  assert.equal(client.getQueryState(odKey)?.isInvalidated, true);
  assert.ok(client.getQueryData(flightQueryKeys.geometry('A')).path !== null);
});

test('executeODBackfill syncs committed chunks on partial failure and never masks write errors', async t => {
  const { flightQueryKeys } = await import('../src/api/flightQueries.ts');
  const { routeQueryKeys } = await import('../src/api/routeQueries.ts');
  const { executeODBackfill } = await import('../src/features/flights/odBackfillProcess.ts');
  const client = new QueryClient();
  t.after(() => client.clear());

  const routeKey = routeQueryKeys.library({});
  client.setQueryData(routeKey, { items: [] });
  const observer = new QueryObserver(client, {
    queryKey: routeKey,
    staleTime: Infinity,
    retry: false,
    queryFn: async () => { throw new Error('refresh boom'); },
  });
  const unsub = observer.subscribe(() => {});
  t.after(unsub);

  for (const key of ['A', 'B']) {
    client.setQueryData(flightQueryKeys.geometry(key), {
      flight_key: key,
      flight_id: key,
      flight: { type: 'FeatureCollection', features: [] },
      path: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'LineString', coordinates: [] }, properties: {} }] },
      match: { status: 'success', has_path: true },
    });
  }

  let call = 0;
  await assert.rejects(
    executeODBackfill(
      client,
      {
        field: 'both',
        targets: [
          { flight_key: 'A', token: 'tA' },
          { flight_key: 'B', token: 'tB' },
        ],
      },
      async () => {
        call += 1;
        if (call === 1) {
          return { updated: 1, preserved: 0, invalidated: 1, skipped: 0, invalidated_keys: ['A'] };
        }
        throw new Error('chunk 2 failed');
      },
      1,
    ),
    error => {
      assert.match(error.message, /已回填 1 架次，保留匹配 0 架次，待重新匹配 1 架次/);
      assert.equal(error.cause?.message, 'chunk 2 failed');
      return true;
    },
  );
  // Committed chunk A was cleared; unexecuted chunk B stays untouched.
  assert.equal(client.getQueryData(flightQueryKeys.geometry('A')).path, null);
  assert.ok(client.getQueryData(flightQueryKeys.geometry('B')).path !== null);
});


test('manual OD edits clear only changed paths even on a disabled map observer', async t => {
  const { flightQueryKeys, invalidateAfterFlightFieldUpdate, updateStandsInBatches, updateRunwaysInBatches } =
    await import('../src/api/flightQueries.ts');
  for (const submit of [updateStandsInBatches, updateRunwaysInBatches]) {
    const { client, definition } = setup(t);
    definition.refresh = invalidateAfterFlightFieldUpdate;
    const geometry = key => client.getQueryData(flightQueryKeys.geometry(key));
    for (const key of ['A', 'B']) {
      const queryKey = flightQueryKeys.geometry(key);
      client.setQueryData(queryKey, { path: { id: key }, match: { status: 'success', has_path: true } });
      t.after(new QueryObserver(client, { queryKey, enabled: false }).subscribe(() => {}));
    }
    definition.updateMany = (keys, value) => submit(keys, value, 2, async chunk => {
      const changed = chunk.filter(key => key === 'B');
      return { updated: changed.length, invalidated_keys: changed };
    });
    const single = await executeFlightFieldUpdate(client, definition, { mode: 'single', keys: ['A'], value: '01' });
    assert.equal(single.updated, 0);
    assert.equal(geometry('A').match.status, 'success');
    const mixed = await executeFlightFieldUpdate(client, definition, { mode: 'batch', keys: ['A', 'B'], value: '01' });
    assert.equal(mixed.updated, 1);
    assert.deepEqual(geometry('A').path, { id: 'A' });
    assert.equal(geometry('B').path, null);
    assert.equal(geometry('B').match.status, 'unmatched');
  }
});

test('all-skipped OD reports an active snapshot refresh failure without claiming a write', async t => {
  const { flightQueryKeys } = await import('../src/api/flightQueries.ts');
  const { executeODBackfill } = await import('../src/features/flights/odBackfillProcess.ts');
  const { client } = setup(t);
  const queryKey = [...flightQueryKeys.od(), 'A'];
  client.setQueryData(queryKey, { token: 'old' });
  const failure = new Error('snapshot unavailable');
  t.after(new QueryObserver(client, { queryKey, staleTime: Infinity, retry: false,
    queryFn: async () => { throw failure; },
  }).subscribe(() => {}));
  const result = await executeODBackfill(client, { field: 'both', targets: [{ flight_key: 'A', token: 'old' }] },
    async () => ({ updated: 0, skipped: 1, preserved: 0, invalidated: 0, invalidated_keys: [] }));
  assert.equal(result.updated, 0);
  assert.equal(result.refreshError, failure);
});
