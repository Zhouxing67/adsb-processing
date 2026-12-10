import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { shortcut } from './inspectionShortcuts';
export function useTableSearchShortcut(table: 'flights' | 'routes', active: boolean, inspecting: boolean) {
  useKeyboardShortcuts([shortcut('search', () => {
    const input = document.querySelector<HTMLInputElement>(`[data-shortcut-context="${table}"] input[data-table-search]`);
    input?.focus(); input?.select();
  })], { scope: 'global', enabled: active, contexts: inspecting ? [table, 'map'] : [table] });
}
