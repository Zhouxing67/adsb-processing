import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
const { tableMemoryKey, readTableMemory, persistTableMemory, useTableMemoryStore } = await import('../src/state/workbench/tableMemory.ts');
Object.defineProperty(globalThis, 'localStorage', { configurable: true, writable: true, value: {} });
const defaults = { filters: { query: '', stands: [], clusterIds: [], issues: false, maximum: null }, page: 1, pageSize: 20, sort: { sortBy: null, sortDir: 'desc' } };

test('table memory persists committed preferences per table and graph but excludes page and selection', t => {
  const values = new Map();
  t.mock.property(globalThis, 'localStorage', { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) });
  const key = tableMemoryKey('flights', 'graph A');
  const value = { ...defaults, filters: { ...defaults.filters, query: 'saved' }, page: 4, pageSize: 50, sort: { sortBy: 'start_time', sortDir: 'asc' } };
  persistTableMemory(key, value);
  assert.equal(JSON.parse(values.get(key)).page, undefined);
  assert.deepEqual(readTableMemory(key, defaults, ['start_time']), { ...value, page: 1 });
  assert.deepEqual(readTableMemory(tableMemoryKey('routes', 'graph A'), defaults, []), defaults);
  assert.deepEqual(readTableMemory(tableMemoryKey('flights', 'graph B'), defaults, []), defaults);
});

test('table memory ignores malformed values and keeps runtime pages across remounts', t => {
  t.mock.property(globalThis, 'localStorage', { getItem: () => JSON.stringify({ filters: { stands: 'bad', clusterIds: ['bad'], issues: 3 }, pageSize: 999, sort: { sortBy: 'invalid' }, page: 99 }) });
  assert.deepEqual(readTableMemory('test', defaults, []), defaults);
  useTableMemoryStore.getState().update('test', defaults, value => ({ ...value, page: 3 }));
  assert.equal(useTableMemoryStore.getState().entries.test.page, 3);
  useTableMemoryStore.setState({ entries: {} });
});
