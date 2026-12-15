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
const base = { status: '', failureType: '', routeId: '', routeLibraryStatus: '', conflictType: '', decodedOdType: '', stands: [], runways: [] };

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
    { status: 'unmatched', decodedOdType: 'stand' },
    { status: 'unmatched', decodedOdType: 'none' },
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
    { status: 'failed', failureType: 'missing_od', decodedOdType: 'stand', stands: [''] },
    { routeLibraryStatus: 'not_rejected', decodedOdType: 'runway', runways: [''] },
    { decodedOdType: 'both' }, { decodedOdType: 'stand_only' },
    { decodedOdType: 'runway_only' }, { decodedOdType: 'none' },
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
  assert.equal(defaultParams.decoded_od_type, undefined);
  assert.equal(countAdvancedFlightFilters(defaultFlightFilters, 100), 0);
});

test('decodedOdType maps to query params and clearable chips without incrementing advanced count', () => {
  const filters = { ...defaultFlightFilters, decodedOdType: 'stand_only', stands: [''] };
  const params = buildFlightQueryParams(filters, []);
  assert.equal(params.decoded_od_type, 'stand_only');
  assert.equal(countAdvancedFlightFilters(filters, 100), 0);

  let patched = null;
  const chips = buildFlightFilterChips(filters, 100, [], patch => { patched = patch; });
  const chip = chips.find(item => item.id === 'decodedOdType');
  assert.ok(chip);
  assert.equal(chip.label, '轨迹解码: 仅解码机位');
  chip.clear();
  assert.deepEqual(patched, { decodedOdType: '' });
});
