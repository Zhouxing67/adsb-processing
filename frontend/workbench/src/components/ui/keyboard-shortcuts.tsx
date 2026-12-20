import { createContext, useContext, useEffect, useRef } from 'react';
import { globalShortcutRegistry } from './keyboard-shortcuts-core';
import type { KeyboardShortcutBinding, ShortcutScope } from './keyboard-shortcuts-core';

export type { KeyboardShortcutBinding } from './keyboard-shortcuts-core';

export const ShortcutsEnabled = createContext(true);
let listenerAttached = false;

function updateContext(event: Event) {
  if (!(event.target instanceof Element)) return;
  const context = event.target.closest<HTMLElement>('[data-shortcut-context]')?.dataset.shortcutContext;
  if (context) globalShortcutRegistry.setContext(context);
}
function handleGlobalKeyDown(event: KeyboardEvent) {
  globalShortcutRegistry.dispatch(event);
}

function syncGlobalListener() {
  if (typeof window === 'undefined') return;
  const shouldAttach = globalShortcutRegistry.hasEntries();
  if (shouldAttach && !listenerAttached) {
    window.addEventListener('keydown', handleGlobalKeyDown);
    window.addEventListener('pointerdown', updateContext, true);
    window.addEventListener('focusin', updateContext, true);
    listenerAttached = true;
  } else if (!shouldAttach && listenerAttached) {
    window.removeEventListener('keydown', handleGlobalKeyDown);
    window.removeEventListener('pointerdown', updateContext, true);
    window.removeEventListener('focusin', updateContext, true);
    listenerAttached = false;
  }
}

interface UseKeyboardShortcutsOptions {
  enabled?: boolean;
  scope?: ShortcutScope;
  contexts?: readonly string[];
}

export function useKeyboardShortcuts(
  bindings: KeyboardShortcutBinding[],
  optionsOrEnabled: boolean | UseKeyboardShortcutsOptions = true,
): void {
  const enabled = useContext(ShortcutsEnabled) && (typeof optionsOrEnabled === 'boolean' ? optionsOrEnabled : (optionsOrEnabled.enabled ?? true));
  const scope: ShortcutScope = typeof optionsOrEnabled === 'boolean' ? 'global' : (optionsOrEnabled.scope ?? 'global');
  const contextsKey = JSON.stringify(typeof optionsOrEnabled === 'boolean' ? null : optionsOrEnabled.contexts ?? null);
  const bindingsRef = useRef(bindings);
  bindingsRef.current = bindings;

  useEffect(() => {
    if (!enabled) return;
    const unregister = globalShortcutRegistry.register(scope, () => bindingsRef.current, JSON.parse(contextsKey) ?? undefined);
    syncGlobalListener();
    return () => {
      unregister();
      syncGlobalListener();
    };
  }, [enabled, scope, contextsKey]);
  useEffect(() => { globalShortcutRegistry.refresh(); });
}
