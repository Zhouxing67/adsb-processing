import { useHotkeys } from '@tanstack/react-hotkeys';
import { shortcut } from './inspectionShortcuts';

interface Catalogue {
  canAppendPage: boolean;
  appendPageToMap(): void;
  page: number;
  setPage(page: number): void;
  loading: boolean;
}

export function useCatalogueShortcuts(table: 'flights' | 'routes' | 'stems',
  { canAppendPage, appendPageToMap, page, setPage, loading }: Catalogue, pages = 0) {
  useHotkeys([
    shortcut('search', () => {
      const input = document.querySelector<HTMLInputElement>(`[data-shortcut-context="${table}"] input[data-table-search]`);
      input?.focus();
      input?.select();
    }),
    shortcut('pinPage', appendPageToMap, canAppendPage),
    shortcut('previousPage', () => setPage(page - 1), !loading && page > 1),
    shortcut('nextPage', () => setPage(page + 1), !loading && page < pages),
  ], { scope: table + '-catalogue' });
}
