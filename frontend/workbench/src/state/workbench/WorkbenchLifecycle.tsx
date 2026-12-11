import { workbenchStateOptions } from '@/api/workbenchQueries';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import { useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useEffect, useRef } from 'react';

/** Root lifecycle only; consumers subscribe directly to individual queries or stores. */
export function WorkbenchLifecycle({ children }: { children: ReactNode }) {
  const query = useQuery(workbenchStateOptions());
  const initialized = useRef(false);
  useEffect(() => {
    if (query.error && !query.data) useStatusStore.getState().setError(query.error.message);
  }, [query.error, query.data]);
  useEffect(() => {
    if (!query.data || initialized.current) return;
    initialized.current = true;
    useStatusStore.getState().setStatus(query.data.flight_mode ? '航班工作台' : '点击图层要素查看详情');
  }, [query.data]);
  return children;
}
