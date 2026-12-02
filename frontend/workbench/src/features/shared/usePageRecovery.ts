import { ApiError } from '@/api/client';
import { useEffect } from 'react';

export function recoveryPage(error: unknown): number | null {
  if (!(error instanceof ApiError)) return null;
  const raw = error.detail?.context?.total_pages;
  if (raw === undefined || raw === null || raw === '') return null;
  const pages = Number(raw);
  return Number.isSafeInteger(pages) && pages >= 0 ? Math.max(1, pages) : null;
}

export function usePageRecovery(error: unknown, setPage: (page: number) => void) {
  const page = recoveryPage(error);
  useEffect(() => { if (page !== null) setPage(page); }, [page, setPage]);
  return page !== null;
}
