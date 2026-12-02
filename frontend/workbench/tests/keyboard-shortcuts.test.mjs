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
  assert.equal(registry.dispatch(keyEvent({ key: 'i', target: null })), true);

  assert.deepEqual(hits, ['confirm', 'issue']);
});
