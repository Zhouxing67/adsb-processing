import type { KeyboardShortcutBinding } from '@/components/ui/keyboard-shortcuts';
import { shortcutActions, type ShortcutAction } from '@/domain/shortcuts';

export function shortcut(action: ShortcutAction, onTrigger: () => void, enabled = true): KeyboardShortcutBinding {
  return { ...shortcutActions[action], id: action, onTrigger, enabled };
}
export function inspectionNavigation(options: {
  keys: string[]; currentKey: string | null; loading: boolean;
  select(key: string): void; showAll(): void; focus(key: string): void;
  stop?(): void; changePage?(delta: -1 | 1): void; page?: number; totalPages?: number;
}): KeyboardShortcutBinding[] {
  const { keys, currentKey, loading, select, showAll, focus, stop, changePage, page = 0, totalPages = 0 } = options;
  const index = keys.indexOf(currentKey ?? '');
  const step = (delta: -1 | 1) => { const key = keys[index < 0 ? delta > 0 ? 0 : keys.length - 1 : index + delta]; if (key) select(key); };
  const canPrev = !loading && keys.length > 0 && index !== 0;
  const canNext = !loading && keys.length > 0 && index !== keys.length - 1;
  return [shortcut('previous', () => step(-1), canPrev), shortcut('previousAlt', () => step(-1), canPrev),
    shortcut('next', () => step(1), canNext), shortcut('nextAlt', () => step(1), canNext),
    shortcut('first', () => select(keys[0]), !loading && keys.length > 0),
    shortcut('last', () => select(keys[keys.length - 1]), !loading && keys.length > 0),
    shortcut('all', showAll, keys.length > 0), shortcut('focus', () => { if (currentKey) focus(currentKey); }, Boolean(currentKey) && !loading),
    ...(stop ? [shortcut('exit', stop)] : []),
    ...(changePage ? [shortcut('previousPage', () => changePage(-1), !loading && page > 1),
      shortcut('nextPage', () => changePage(1), !loading && page < totalPages)] : [])];
}
