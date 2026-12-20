import type { InspectionNavigation } from './useInspectionNavigation';
import { shortcutActions, type ShortcutAction } from '@/domain/shortcuts';

// These controls own focus even for letters the browser doesn't consume.
function workspaceFocus() {
  return !document.activeElement?.closest('[role="checkbox"], [role="radio"], [role="switch"], [role="slider"], [role="separator"], [role="combobox"], [role="listbox"]');
}

export function shortcut(action: ShortcutAction, callback: () => void, enabled = true) {
  return { hotkey: shortcutActions[action], callback, options: { enabled: enabled && workspaceFocus } };
}

export function taskNavigation(queue: InspectionNavigation) {
  const { isolatedKey: key, loading, step, focus } = queue;
  return [
    shortcut('previousTask', () => step(-1), !loading),
    shortcut('nextTask', () => step(1), !loading),
    shortcut('focus', () => { if (key) focus(key); }, Boolean(key) && !loading),
  ];
}

export function inspectionNavigation(queue: InspectionNavigation, open: (key: string) => void) {
  const { navigationKeys: keys, isolatedKey: key, loading, step, select, showAll } = queue;
  return [
    shortcut('previous', () => step(-1), !loading),
    shortcut('next', () => step(1), !loading),
    shortcut('first', () => select(keys[0]), !loading && keys.length > 0),
    shortcut('last', () => select(keys[keys.length - 1]), !loading && keys.length > 0),
    shortcut('exit', showAll),
    shortcut('enter', () => { if (key) open(key); }, !!key && !loading),
  ];
}

export function rowNavigation(index: number, count: number, select: (index: number) => void, ready: boolean) {
  const active = ready && count > 0;
  return [
    shortcut('first', () => select(0), active),
    shortcut('last', () => select(count - 1), active),
    shortcut('previous', () => select(index < 0 ? count - 1 : index - 1), active && index !== 0),
    shortcut('next', () => select(index + 1), active && index < count - 1),
  ];
}
