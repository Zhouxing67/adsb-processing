export type ShortcutScope = 'modal' | 'dialog' | 'editor' | 'inspection' | 'global';

export interface KeyboardShortcutBinding {
  /** Key value matched against KeyboardEvent.key (case-insensitive for single letters). */
  key: string;
  id?: string;
  enabled?: boolean;
  repeat?: boolean;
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
  contexts?: readonly string[];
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
  repeat?: boolean;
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
  if (typeof target.closest === 'function' && target.closest('[role="listbox"],[role="combobox"],[role="checkbox"],[role="radio"],[role="switch"],[role="slider"],[role="separator"]')) return true;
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
    (binding.key === '?' && binding.shift === undefined || Boolean(binding.shift) === Boolean(event.shiftKey))
  );
}

export class ShortcutRegistry {
  private nextId = 1;
  private entries: ShortcutRegistration[] = [];
  private context = 'map';
  private signature = '';
  private version = 0;
  private listeners = new Set<() => void>();
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  getVersion = () => this.version;
  setContext(context: string) { if (this.context !== context) { this.context = context; this.refresh(); } }
  getContext = () => this.context;
  refresh() {
    const signature = JSON.stringify([this.context, this.orderedEntries().map(entry => [entry.scope, entry.contexts,
      entry.getBindings().map(binding => [binding.id, binding.key, binding.mod, binding.alt, binding.shift, binding.label, binding.category, binding.enabled, binding.repeat])])]);
    if (signature === this.signature) return;
    this.signature = signature;
    this.version++;
    this.listeners.forEach(listener => listener());
  }

  register(scope: ShortcutScope, getBindings: () => KeyboardShortcutBinding[], contexts?: readonly string[]): () => void {
    const id = this.nextId++;
    this.entries.push({ id, scope, getBindings, contexts });
    this.refresh();
    return () => {
      this.entries = this.entries.filter(entry => entry.id !== id);
      this.refresh();
    };
  }

  hasEntries(): boolean {
    return this.entries.length > 0;
  }

  getActiveShortcuts(): Array<KeyboardShortcutBinding & { scope: ShortcutScope }> {
    const ordered = this.orderedEntries();
    return ordered.filter(entry => !entry.contexts || entry.contexts.includes(this.context)).flatMap(entry =>
      entry.getBindings().filter(binding => binding.enabled !== false).map(binding => ({ ...binding, scope: entry.scope })),
    );
  }

  getConflicts(): Array<{ chord: string; labels: string[] }> {
    const groups = new Map<string, string[]>();
    for (const binding of this.getActiveShortcuts()) {
      const chord = JSON.stringify([binding.scope, binding.key.toLowerCase(), !!binding.mod, !!binding.shift, !!binding.alt]);
      const labels = groups.get(chord) ?? [];
      labels.push(binding.label ?? binding.key);
      groups.set(chord, labels);
    }
    return [...groups].filter(([, labels]) => labels.length > 1).map(([chord, labels]) => ({ chord, labels }));
  }

  dispatch(event: ShortcutKeyEventLike): boolean {
    if (event.defaultPrevented || event.isComposing) return false;
    // Tabs own navigation and activation keys, but must not suppress workspace actions.
    if (isElementLike(event.target) && typeof event.target.closest === 'function'
      && event.target.closest('[role="tab"]')
      && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', ' ', 'Enter'].includes(event.key)) return false;

    const ordered = this.orderedEntries();
    const hasModal = ordered.some(entry => entry.scope === 'modal');
    const hasDialog = ordered.some(entry => entry.scope === 'dialog');
    const editable = isEditableTarget(event.target);
    const inModalDialog = isInsideModalDialog(event.target);
    const inButton = isButtonTarget(event.target);
    const targetContext = isElementLike(event.target) && typeof event.target.closest === 'function'
      ? event.target.closest<HTMLElement>('[data-shortcut-context]')?.dataset.shortcutContext : undefined;
    const context = targetContext ?? this.context;

    for (const entry of ordered) {
      if (hasModal && entry.scope !== 'modal') continue;
      if (hasDialog && !['modal', 'dialog'].includes(entry.scope)) continue;
      if (inModalDialog && entry.scope !== 'modal' && entry.scope !== 'dialog') continue;

      if (entry.contexts && !entry.contexts.includes(context)) continue;
      for (const binding of entry.getBindings()) {
        if (!binding.allowInInput && editable) continue;
        if (binding.ignoreInButton && inButton) continue;
        if (!matchesModifiers(event, binding)) continue;
        if (!matchesKey(event.key, binding.key)) continue;

        if (entry.scope === 'inspection' || entry.scope === 'global') {
          const ambiguous = ordered.some(other => other.id !== entry.id && other.scope === entry.scope
            && (!other.contexts || other.contexts.includes(context))
            && other.getBindings().some(candidate => matchesKey(event.key, candidate.key) && matchesModifiers(event, candidate)));
          if (ambiguous) { event.preventDefault(); return true; }
        }
        // A disabled or non-repeatable action still owns its chord: never fall through to another queue.
        if (binding.enabled === false || event.repeat && !binding.repeat) { event.preventDefault(); return true; }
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
