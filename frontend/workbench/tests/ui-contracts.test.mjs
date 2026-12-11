import test from 'node:test';
import assert from 'node:assert/strict';
import { inspectDesignSource, applyDesignExceptions, checkDesignContracts } from '../scripts/design-contracts.mjs';

const file = 'src/features/flights/Example.tsx';
const inspect = text => inspectDesignSource(text, file);
const issue = inspect('<IconActionButton inline label="定位" className="h-5" />')[0];
const entry = { id: 'DS-TEMP-001', rule: 'DS001', file, anchor: 'label="定位"',
  reason: 'Legacy host requires a compact target until its shared layout is migrated', owner: 'workbench',
  createdOn: '2026-12-01', expiresOn: '2026-12-31', removalCondition: 'Migrate the host to the public inline layout' };
const registry = exceptions => ({ version: 1, exceptions });
const apply = (issues, exceptions) => applyDesignExceptions(issues, registry(exceptions), '2026-12-11');

test('production views follow design contracts and have no stale exceptions', () => {
  assert.deepEqual(checkDesignContracts(), { violations: [], errors: [] });
});
test('semantic role checks reject local appearance and geometry overrides', () => {
  assert.deepEqual(inspect(`
    <IconActionButton inline label="定位" className="w-[18px]" />
    <IconActionButton inline label="定位" style={{ height: 18 }} />
    <IconActionButton label="显示" aria-pressed={visible} />
    <StatusBadge className="bg-primary" />
    <StatusBadge className="text-accent-amber font-bold" />
    <StatusBadge style={{ color: 'red' }} />
    <Table />
    <PopoverContent className="px-2 shadow-sm" />
  `).map(issue => issue.rule), ['DS001', 'DS001', 'DS002', 'DS003', 'DS003', 'DS003', 'DS004', 'DS005']);
});
test('checks follow imported aliases while leaving ordinary layout and semantic props available', () => {
  assert.equal(inspect(`import { IconActionButton as Action } from '@/components/ui/workbench-shell';
    <Action inline className="h-5" label="定位" />`)[0].rule, 'DS001');
  assert.deepEqual(inspect(`
    <div className="h-5 px-2" />
    <IconActionButton inline={false} size="icon" label="定位" className="h-8" />
    <IconActionButton inline active={visible} aria-pressed={visible} label="显示" />
    <StatusBadge tone="warning" compact className="cursor-help ml-2" />
    <Table actionSlots={0} /><PopoverContent padding="menu" className="w-80" />
  `), []);
});
test('exact temporary exceptions waive one matching violation', () => {
  assert.deepEqual(apply([issue], [entry]), { violations: [], errors: [] });
});
test('expired, future and overlong exceptions fail the gate', () => {
  for (const dates of [
    { expiresOn: '2026-12-11' }, { expiresOn: '2026-02-30' },
    { createdOn: '2026-12-12' }, { expiresOn: '2027-12-31' },
  ]) assert.ok(apply([issue], [{ ...entry, ...dates }]).errors.length);
});
test('stale, ambiguous and overlapping exceptions cannot hide regressions', () => {
  assert.ok(apply([], [entry]).errors.length);
  assert.ok(apply([issue, { ...issue, line: 9 }], [entry]).errors.length);
  assert.ok(apply([issue], [entry, { ...entry, id: 'DS-TEMP-002' }]).errors.length);
});
test('exception metadata and exact scope are mandatory', () => {
  for (const change of [{ reason: '' }, { owner: '' }, { removalCondition: '' },
    { file: 'src/features/**/*.tsx' }, { file: 'src/features/../app/Example.tsx' }, { rule: 'UNKNOWN' }]) {
    assert.ok(apply([issue], [{ ...entry, ...change }]).errors.length);
  }
  assert.ok(applyDesignExceptions([issue], { exceptions: [] }).errors.length);
});
