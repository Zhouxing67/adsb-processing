import type { InspectionNavigation } from './useInspectionNavigation';
import type { KeyboardShortcutBinding } from '@/components/ui/keyboard-shortcuts';
import { shortcutActions, type ShortcutAction } from '@/domain/shortcuts';

export function shortcut(action: ShortcutAction, onTrigger: () => void, enabled = true): KeyboardShortcutBinding {
  return { ...shortcutActions[action], id: action, onTrigger, enabled };
}
export function inspectionNavigation(options: InspectionNavigation): KeyboardShortcutBinding[] {
  const { keys, isolatedKey: currentKey, loading, select, showAll, focus, changePage, page, totalPages } = options;
  const index = keys.indexOf(currentKey ?? '');
  const step = (delta: -1 | 1) => options.step(delta, index);
  const canPrev = !loading && keys.length > 0 && index !== 0;
  const canNext = !loading && keys.length > 0 && index !== keys.length - 1;
  return [shortcut('previous', () => step(-1), canPrev), shortcut('previousAlt', () => step(-1), canPrev),
    shortcut('next', () => step(1), canNext), shortcut('nextAlt', () => step(1), canNext),
    shortcut('first', () => select(keys[0]), !loading && keys.length > 0),
    shortcut('last', () => select(keys[keys.length - 1]), !loading && keys.length > 0),
    shortcut('all', showAll, keys.length > 0), shortcut('focus', () => { if (currentKey) focus(currentKey); }, Boolean(currentKey) && !loading),
    shortcut('exit', showAll),
    shortcut('previousPage', () => changePage(-1), !loading && page > 1),
    shortcut('nextPage', () => changePage(1), !loading && page < totalPages)];
}
