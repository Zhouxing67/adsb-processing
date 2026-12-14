import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
const { flightFilterConflict } = await import('../src/domain/flightFilterCompatibility.ts');
const {
  buildFlightFilterChips,
  buildFlightQueryParams,
  countAdvancedFlightFilters,
} = await import('../src/features/flights/flightFilterHelpers.ts');
const { defaultFlightFilters } = await import('../src/state/flights/storage.ts');
const base = { status: '', failureType: '', routeId: '', routeLibraryStatus: '', conflictType: '', stands: [], runways: [] };

test('contradictory filters report a conflict without rewriting the chosen values', () => {
  for (const criteria of [
    { status: 'success', failureType: 'missing_od' },
    { status: 'failed', routeLibraryStatus: 'rejected' },
    { status: 'unmatched', routeLibraryStatus: 'not_rejected' },
    { failureType: 'missing_od', routeLibraryStatus: 'unimported' },
    { status: 'unmatched', routeId: 'R1' },
    { failureType: 'missing_od', routeId: 'R1' },
    { status: 'unmatched', conflictType: 'any' },
    { status: 'unmatched', conflictType: 'none' },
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
    { status: 'success', routeLibraryStatus: 'rejected' },
    { status: 'success', routeLibraryStatus: 'not_rejected' },
    { routeLibraryStatus: 'unimported', stands: [''] },
    { routeLibraryStatus: 'not_rejected', runways: [''] },
    { routeLibraryStatus: 'imported', conflictType: 'any' },
    { status: 'success', conflictType: 'both' },
    { status: 'failed', conflictType: 'any' }, { status: 'failed', conflictType: 'none' },
    { stands: ['', '010'] },
    { runways: [''] }, { status: 'unmatched' },
  ]) assert.equal(flightFilterConflict({ ...base, ...criteria }), null, JSON.stringify(criteria));
});

test('routeLibraryStatus maps to query params, advanced count, and clearable chips', () => {
  const filters = { ...defaultFlightFilters, routeLibraryStatus: 'not_rejected', stands: [''] };
  const params = buildFlightQueryParams(filters, []);
  assert.equal(params.route_library_status, 'not_rejected');
  assert.deepEqual(params.stands, ['']);
  assert.equal(countAdvancedFlightFilters(filters, 100), 1);

  let patched = null;
  const chips = buildFlightFilterChips(filters, 100, [], patch => { patched = patch; });
  const routeChip = chips.find(chip => chip.id === 'routeLibraryStatus');
  assert.ok(routeChip);
  assert.equal(routeChip.label, '路径库状态: 未拒绝');
  routeChip.clear();
  assert.deepEqual(patched, { routeLibraryStatus: '' });

  const defaultParams = buildFlightQueryParams(defaultFlightFilters, []);
  assert.equal(defaultParams.route_library_status, undefined);
  assert.equal(countAdvancedFlightFilters(defaultFlightFilters, 100), 0);
});
