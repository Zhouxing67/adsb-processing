import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { shortcutActions, hotkeyDefaults, flightScopes } = await import('../src/domain/shortcuts.ts');
const { rowNavigation, inspectionNavigation, taskNavigation } = await import('../src/features/shared/inspectionShortcuts.ts');

test('one root task survives drill-down, without hidden parent table commands', () => {
  for (const pane of ['stem-routes', 'stem-flights']) {
    assert.deepEqual(flightScopes(pane, 'routes', false, false, true), ['stems', pane]);
    assert.deepEqual(flightScopes(pane, 'routes', false, true, true), []);
  }
  assert.deepEqual(flightScopes('route-flights', 'flights', false, false, true), ['routes', 'route-flights']);
  assert.deepEqual(flightScopes('observations', 'flights', true, false, true), ['routes', 'observations']);
  assert.deepEqual(flightScopes('observations', 'routes', false, false, true), ['flights', 'observations']);
  assert.deepEqual(flightScopes('observations', 'routes', true, true, true), ['observations']);
  assert.deepEqual(flightScopes('map', 'routes', true, true, true), []);
});

test('map follows its category and only exposes catalogue actions for a table source', () => {
  for (const category of ['routes', 'flights']) {
    assert.deepEqual(flightScopes('map', category, false, false, false), [category, category + '-table', 'map']);
    assert.deepEqual(flightScopes('map', category, false, false, true),
      [category, category + '-table', category + '-catalogue', 'map']);
  }
  assert.deepEqual(flightScopes('map', 'layers', false, false, true), ['map']);
});

test('only scoped Enter, Escape and Space actions may share a chord', () => {
  const owners = new Map();
  for (const [id, action] of Object.entries(shortcutActions)) {
    assert.equal(action.id, id);
    assert.ok(action.meta.name);
    const chord = action.hotkey;
    owners.set(chord, [...(owners.get(chord) ?? []), id]);
  }
  assert.deepEqual([...owners].filter(([, ids]) => ids.length > 1), [
    ['Escape', ['exit', 'back']], ['Space', ['checkRow', 'mark']], ['Enter', ['enter', 'commit', 'confirm']],
  ]);
  for (const key of ['A', 'L']) assert.equal(owners.has(key), false);
  assert.deepEqual(owners.get('2'), ['toolSplit']);
});

test('only movement and paging allow automatic repeat', () => {
  assert.equal(hotkeyDefaults.hotkey.requireReset, true);
  assert.equal(hotkeyDefaults.hotkey.ignoreDefaultPrevented, true);
  assert.equal(hotkeyDefaults.hotkey.ignoreInputs, true);
  assert.deepEqual(Object.values(shortcutActions).filter(item => item.options?.requireReset === false)
    .map(item => item.hotkey).sort(), ['ArrowDown', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'PageDown', 'PageUp']);
});

test('local navigation cannot shadow task keys and Enter uses the isolated object', () => {
  const opened = [];
  const queue = { navigationKeys: ['A', 'B'], isolatedKey: 'B', loading: false };
  const table = inspectionNavigation(queue, key => opened.push(key));
  const root = taskNavigation(queue).map(binding => binding.hotkey.hotkey);
  for (const item of [...table, ...rowNavigation(0, 2, () => {}, true)]) {
    assert.ok(!root.includes(item.hotkey.hotkey));
  }
  table.find(item => item.hotkey.id === 'enter').callback();
  assert.deepEqual(opened, ['B']);
  assert.equal(inspectionNavigation({ ...queue, isolatedKey: null }, () => {})
    .find(item => item.hotkey.id === 'enter').options.enabled, false);
});

test('subview arrows stop at both edges and start from either end when unselected', () => {
  const selected = [];
  const binding = (index, action) => rowNavigation(index, 2, row => selected.push(row), true)
    .find(item => item.hotkey.id === action);
  assert.equal(binding(0, 'previous').options.enabled, false);
  assert.equal(binding(1, 'next').options.enabled, false);
  binding(-1, 'previous').callback();
  binding(-1, 'next').callback();
  assert.deepEqual(selected, [1, 0]);
});
