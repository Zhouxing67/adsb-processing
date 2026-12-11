import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { ShortcutRegistry } = await import('../src/components/ui/keyboard-shortcuts-core.ts');

function keyEvent(overrides = {}) {
  let prevented = false;
  return {
    key: 'Escape',
    ctrlKey: false,
    metaKey: false,
    shiftKey: false,
    altKey: false,
    defaultPrevented: false,
    isComposing: false,
    target: null,
    preventDefault() {
      prevented = true;
    },
    get wasPrevented() {
      return prevented;
    },
    ...overrides,
  };
}

test('focused tabs allow workspace actions while keeping their navigation and activation keys', () => {
  const registry = new ShortcutRegistry();
  const hits = [];
  const actionKeys = ['l', 'f', 'm', 'v', 'x', 'c', 'a', 'p'];
  const tabKeys = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', ' ', 'Enter'];
  registry.register('inspection', () => [...actionKeys, ...tabKeys].map(key => ({
    key, onTrigger: () => hits.push(key),
  })), ['map']);
  const tabTarget = { tagName: 'BUTTON', closest: selector => selector.includes('[role="tab"]') ? tabTarget : null };
  for (const key of actionKeys) assert.equal(registry.dispatch(keyEvent({ key, target: tabTarget })), true);
  assert.deepEqual(hits, actionKeys);
  for (const key of tabKeys) {
    const event = keyEvent({ key, target: tabTarget });
    assert.equal(registry.dispatch(event), false);
    assert.equal(event.wasPrevented, false);
  }
  assert.deepEqual(hits, actionKeys);
  for (const tagName of ['INPUT', 'TEXTAREA', 'SELECT']) {
    const target = { tagName, closest: () => null };
    for (const key of actionKeys) assert.equal(registry.dispatch(keyEvent({ key, target })), false);
  }
  assert.deepEqual(hits, actionKeys);
});

test('scope priority lets modal and dialog intercept Escape and blocks editor while dialog is open', () => {
  const registry = new ShortcutRegistry();
  const hits = [];

  const unregEditor = registry.register('editor', () => [
    { key: 'Escape', label: 'exit tool', onTrigger: () => hits.push('editor:esc') },
    { key: 'z', mod: true, label: 'undo', onTrigger: () => hits.push('editor:undo') },
  ]);
  const unregDialog = registry.register('dialog', () => [
    { key: 'Escape', label: 'close dialog', onTrigger: () => hits.push('dialog:esc') },
  ]);

  const esc = keyEvent({ key: 'Escape' });
  assert.equal(registry.dispatch(esc), true);
  assert.equal(esc.wasPrevented, true);
  assert.deepEqual(hits, ['dialog:esc']);

  // While dialog is open, editor shortcuts (even non-conflicting ones like Ctrl+Z) are blocked.
  assert.equal(registry.dispatch(keyEvent({ key: 'z', ctrlKey: true })), false);
  assert.deepEqual(hits, ['dialog:esc']);

  // Modal blocks everything beneath it.
  const unregModal = registry.register('modal', () => [
    { key: 'Escape', label: 'close modal', onTrigger: () => hits.push('modal:esc') },
  ]);
  assert.equal(registry.dispatch(keyEvent({ key: 'Escape' })), true);
  assert.deepEqual(hits, ['dialog:esc', 'modal:esc']);

  unregModal();
  unregDialog();

  // After dialog closes, editor shortcuts work again.
  assert.equal(registry.dispatch(keyEvent({ key: 'z', ctrlKey: true })), true);
  assert.deepEqual(hits, ['dialog:esc', 'modal:esc', 'editor:undo']);

  unregEditor();
  assert.equal(registry.hasEntries(), false);
});

test('modifiers match strictly so Ctrl+Shift+Z does not trigger Ctrl+Z', () => {
  const registry = new ShortcutRegistry();
  const hits = [];

  registry.register('editor', () => [
    { key: 'z', mod: true, onTrigger: () => hits.push('undo') },
    { key: 's', mod: true, onTrigger: () => hits.push('save') },
  ]);

  assert.equal(registry.dispatch(keyEvent({ key: 'z', ctrlKey: true, shiftKey: true })), false);
  assert.equal(registry.dispatch(keyEvent({ key: 'z', metaKey: true })), true);
  assert.equal(registry.dispatch(keyEvent({ key: 'S', ctrlKey: true })), true);
  assert.deepEqual(hits, ['undo', 'save']);
});

test('editable targets, buttons with ignoreInButton, and alertdialogs are respected', () => {
  const registry = new ShortcutRegistry();
  const hits = [];

  registry.register('dialog', () => [
    { key: 'Enter', ignoreInButton: true, onTrigger: () => hits.push('confirm') },
  ]);
  registry.register('inspection', () => [
    { key: 'i', onTrigger: () => hits.push('issue') },
  ]);

  const inputTarget = { tagName: 'INPUT', isContentEditable: false, closest: () => null };
  const buttonTarget = { tagName: 'BUTTON', isContentEditable: false, closest: () => null };
  const alertDialogTarget = {
    tagName: 'DIV',
    isContentEditable: false,
    closest: selector => (selector.includes('alertdialog') ? {} : null),
  };

  assert.equal(registry.dispatch(keyEvent({ key: 'Enter', target: inputTarget })), false);
  assert.equal(registry.dispatch(keyEvent({ key: 'Enter', target: buttonTarget })), false);
  assert.equal(registry.dispatch(keyEvent({ key: 'Enter', target: null })), true);

  assert.equal(registry.dispatch(keyEvent({ key: 'i', target: alertDialogTarget })), false);
  assert.equal(registry.dispatch(keyEvent({ key: 'i', target: null })), false);

  assert.deepEqual(hits, ['confirm']);
});


test('context ownership survives layout changes and ambiguous chords fail closed', () => {
  const registry = new ShortcutRegistry();
  const hits = [];
  registry.register('inspection', () => [{ key: 'v', onTrigger: () => hits.push('routes') }], ['routes', 'map']);
  registry.register('inspection', () => [{ key: 'v', onTrigger: () => hits.push('flights') }], ['flights']);
  registry.setContext('routes');
  registry.dispatch(keyEvent({ key: 'v' }));
  registry.setContext('flights');
  registry.dispatch(keyEvent({ key: 'v' }));
  registry.register('inspection', () => [{ key: 'v', label: 'duplicate', onTrigger: () => hits.push('unexpected') }], ['flights']);
  assert.equal(registry.getConflicts().length, 1);
  assert.equal(registry.dispatch(keyEvent({ key: 'v' })), true);
  assert.deepEqual(hits, ['routes', 'flights']);
});

test('repeat and unavailable actions consume their chord without executing or falling through', () => {
  const registry = new ShortcutRegistry();
  const hits = [];
  registry.register('global', () => [{ key: 'v', onTrigger: () => hits.push('fallback') }]);
  registry.register('inspection', () => [
    { key: 'v', enabled: false, onTrigger: () => hits.push('disabled') },
    { key: 'i', onTrigger: () => hits.push('toggle') },
    { key: 'ArrowDown', repeat: true, onTrigger: () => hits.push('next') },
  ]);
  assert.equal(registry.dispatch(keyEvent({ key: 'v' })), true);
  registry.dispatch(keyEvent({ key: 'i', repeat: true }));
  registry.dispatch(keyEvent({ key: 'ArrowDown', repeat: true }));
  assert.deepEqual(hits, ['next']);
});

test('question mark works across Shift layouts and Space leaves focused controls alone', () => {
  const registry = new ShortcutRegistry();
  const hits = [];
  registry.register('global', () => [{ key: '?', onTrigger: () => hits.push('help') }]);
  registry.register('inspection', () => [{ key: ' ', ignoreInButton: true, onTrigger: () => hits.push('mark') }]);
  registry.dispatch(keyEvent({ key: '?', shiftKey: true }));
  registry.dispatch(keyEvent({ key: '?' }));
  assert.equal(registry.dispatch(keyEvent({ key: ' ', target: { tagName: 'BUTTON', closest: () => null } })), false);
  assert.equal(registry.dispatch(keyEvent({ key: 'v', isComposing: true })), false);
  assert.deepEqual(hits, ['help', 'help']);
});
