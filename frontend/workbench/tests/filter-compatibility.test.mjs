import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
const { flightFilterConflict } = await import('../src/domain/flightFilterCompatibility.ts');
const base = { status: '', failureType: '', routeId: '', rejectedRoutes: false, conflictType: '', odField: '', odState: '', stands: [], runways: [] };

test('contradictory filters report a conflict without rewriting the chosen values', () => {
  for (const criteria of [
    { status: 'success', failureType: 'missing_od' },
    { status: 'failed', rejectedRoutes: true },
    { status: 'unmatched', routeId: 'R1' },
    { failureType: 'missing_od', routeId: 'R1' },
    { status: 'unmatched', conflictType: 'any' },
    { status: 'unmatched', conflictType: 'none' },
    { status: 'failed', odState: 'ready' },
    { failureType: 'missing_od', odState: 'pending' },
    { odField: 'stand', odState: 'accepted' },
    { odField: 'stand', stands: ['010'] },
    { odField: 'runway', runways: ['09'] },
  ]) {
    const filters = { ...base, ...criteria };
    const before = structuredClone(filters);
    assert.ok(flightFilterConflict(filters), JSON.stringify(criteria));
    assert.deepEqual(filters, before);
  }
});

test('independent flags and compatible endpoint filters can be combined', () => {
  for (const criteria of [
    { status: 'failed', failureType: 'missing_od' }, { failureType: 'missing_od' },
    { status: 'success', rejectedRoutes: true }, { status: 'success', conflictType: 'both' },
    { status: 'failed', conflictType: 'any' }, { status: 'failed', conflictType: 'none' }, { status: 'unmatched', odState: 'unavailable' },
    { status: 'failed', odState: 'accepted' }, { odField: 'stand', stands: ['', '010'] },
    { odField: 'runway', runways: [''] }, { status: 'unmatched' },
  ]) assert.equal(flightFilterConflict({ ...base, ...criteria }), null, JSON.stringify(criteria));
});
