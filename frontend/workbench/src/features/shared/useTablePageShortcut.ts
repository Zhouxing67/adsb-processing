import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { shortcut } from './inspectionShortcuts';

export function useTablePageShortcut(table: 'flights' | 'routes', active: boolean, inspecting: boolean, available: boolean, appendPage: () => void) {
  useKeyboardShortcuts([shortcut('pinPage', appendPage, available)], {
    scope: 'global', enabled: active, contexts: inspecting ? [table, 'map'] : [table],
  });
}
