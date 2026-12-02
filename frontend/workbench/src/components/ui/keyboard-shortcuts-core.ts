export type ShortcutScope = 'modal' | 'dialog' | 'editor' | 'inspection' | 'global';

export interface KeyboardShortcutBinding {
  /** Key value matched against KeyboardEvent.key (case-insensitive for single letters). */
  key: string;
  /** Require Ctrl (Windows/Linux) or Meta/Cmd (macOS). Default false. */
  mod?: boolean;
  /** Require Shift key. Default false. */
  shift?: boolean;
  /** Require Alt/Option key. Default false. */
  alt?: boolean;
  /** Human-readable action description for documentation/help overlays. */
  label?: string;
  /** Logical category for grouping shortcuts. */
  category?: string;
  /** Skip triggering when focus is on a button (useful for Enter confirmation). */
  ignoreInButton?: boolean;
  /** Allow triggering even when focus is inside an editable input/textarea/select. */
  allowInInput?: boolean;
  /** Prevent browser default scrolling/behavior when matched (default true). */
  preventDefault?: boolean;
  /** Handler invoked when the shortcut matches. */
  onTrigger(event: KeyboardEvent): void;
}

export interface ShortcutRegistration {
  id: number;
  scope: ShortcutScope;
  getBindings(): KeyboardShortcutBinding[];
}

const SCOPE_PRIORITY: Record<ShortcutScope, number> = {
  modal: 4,
  dialog: 3,
  editor: 2,
  inspection: 1,
  global: 0,
};

export interface ShortcutKeyEventLike {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  shiftKey: boolean;
  altKey: boolean;
  defaultPrevented: boolean;
  isComposing?: boolean;
  target: EventTarget | null;
  preventDefault(): void;
}

function isElementLike(target: EventTarget | null): target is HTMLElement {
  return Boolean(target && typeof target === 'object' && 'tagName' in target);
}

export function isEditableTarget(target: EventTarget | null): boolean {
  if (!isElementLike(target)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (typeof target.closest === 'function' && target.closest('[role="listbox"]')) return true;
  return false;
}

export function isInsideModalDialog(target: EventTarget | null): boolean {
  if (!isElementLike(target) || typeof target.closest !== 'function') return false;
  return Boolean(target.closest('[role="dialog"], [role="alertdialog"]'));
}

export function isButtonTarget(target: EventTarget | null): boolean {
  if (!isElementLike(target)) return false;
  if (target.tagName === 'BUTTON') return true;
  return typeof target.closest === 'function' && Boolean(target.closest('button'));
}

function matchesKey(eventKey: string, bindingKey: string): boolean {
  if (bindingKey.length === 1) {
    return eventKey.toLowerCase() === bindingKey.toLowerCase();
  }
  return eventKey === bindingKey;
}

function matchesModifiers(event: ShortcutKeyEventLike, binding: KeyboardShortcutBinding): boolean {
  const modPressed = Boolean(event.ctrlKey || event.metaKey);
  return (
    Boolean(binding.mod) === modPressed &&
    Boolean(binding.alt) === Boolean(event.altKey) &&
    Boolean(binding.shift) === Boolean(event.shiftKey)
  );
}

export class ShortcutRegistry {
  private nextId = 1;
  private entries: ShortcutRegistration[] = [];

  register(scope: ShortcutScope, getBindings: () => KeyboardShortcutBinding[]): () => void {
    const id = this.nextId++;
    this.entries.push({ id, scope, getBindings });
    return () => {
      this.entries = this.entries.filter(entry => entry.id !== id);
    };
  }

  hasEntries(): boolean {
    return this.entries.length > 0;
  }

  getActiveShortcuts(): Array<KeyboardShortcutBinding & { scope: ShortcutScope }> {
    const ordered = this.orderedEntries();
    return ordered.flatMap(entry =>
      entry.getBindings().map(binding => ({ ...binding, scope: entry.scope })),
    );
  }

  dispatch(event: ShortcutKeyEventLike): boolean {
    if (event.defaultPrevented || event.isComposing) return false;

    const ordered = this.orderedEntries();
    const hasModal = ordered.some(entry => entry.scope === 'modal');
    const hasDialog = ordered.some(entry => entry.scope === 'dialog');
    const editable = isEditableTarget(event.target);
    const inModalDialog = isInsideModalDialog(event.target);
    const inButton = isButtonTarget(event.target);

    for (const entry of ordered) {
      if (hasModal && entry.scope !== 'modal') continue;
      if (hasDialog && entry.scope === 'editor') continue;
      if (inModalDialog && entry.scope !== 'modal' && entry.scope !== 'dialog') continue;

      for (const binding of entry.getBindings()) {
        if (!binding.allowInInput && editable) continue;
        if (binding.ignoreInButton && inButton) continue;
        if (!matchesModifiers(event, binding)) continue;
        if (!matchesKey(event.key, binding.key)) continue;

        if (binding.preventDefault !== false) event.preventDefault();
        binding.onTrigger(event as KeyboardEvent);
        return true;
      }
    }
    return false;
  }

  private orderedEntries(): ShortcutRegistration[] {
    return [...this.entries].sort((left, right) => {
      const priorityDiff = SCOPE_PRIORITY[right.scope] - SCOPE_PRIORITY[left.scope];
      if (priorityDiff !== 0) return priorityDiff;
      return right.id - left.id;
    });
  }
}

export const globalShortcutRegistry = new ShortcutRegistry();
