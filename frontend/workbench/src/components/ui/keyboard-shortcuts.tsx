import { useEffect, useRef } from 'react';
import { globalShortcutRegistry } from './keyboard-shortcuts-core';
import type { KeyboardShortcutBinding, ShortcutScope } from './keyboard-shortcuts-core';

export type { KeyboardShortcutBinding, ShortcutScope } from './keyboard-shortcuts-core';

let listenerAttached = false;

function handleGlobalKeyDown(event: KeyboardEvent) {
  globalShortcutRegistry.dispatch(event);
}

function syncGlobalListener() {
  if (typeof window === 'undefined') return;
  const shouldAttach = globalShortcutRegistry.hasEntries();
  if (shouldAttach && !listenerAttached) {
    window.addEventListener('keydown', handleGlobalKeyDown);
    listenerAttached = true;
  } else if (!shouldAttach && listenerAttached) {
    window.removeEventListener('keydown', handleGlobalKeyDown);
    listenerAttached = false;
  }
}

export interface UseKeyboardShortcutsOptions {
  enabled?: boolean;
  scope?: ShortcutScope;
}

export function useKeyboardShortcuts(
  bindings: KeyboardShortcutBinding[],
  optionsOrEnabled: boolean | UseKeyboardShortcutsOptions = true,
): void {
  const enabled = typeof optionsOrEnabled === 'boolean' ? optionsOrEnabled : (optionsOrEnabled.enabled ?? true);
  const scope: ShortcutScope = typeof optionsOrEnabled === 'boolean' ? 'global' : (optionsOrEnabled.scope ?? 'global');
  const bindingsRef = useRef(bindings);
  bindingsRef.current = bindings;

  useEffect(() => {
    if (!enabled) return;
    const unregister = globalShortcutRegistry.register(scope, () => bindingsRef.current);
    syncGlobalListener();
    return () => {
      unregister();
      syncGlobalListener();
    };
  }, [enabled, scope]);
}

interface KeyboardShortcutsProps {
  enabled?: boolean;
  scope?: ShortcutScope;
  bindings: KeyboardShortcutBinding[];
}

/** Declarative shared keyboard-shortcut listener component. */
export function KeyboardShortcuts({ enabled = true, scope = 'global', bindings }: KeyboardShortcutsProps) {
  useKeyboardShortcuts(bindings, { enabled, scope });
  return null;
}
