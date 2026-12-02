import { workbenchStateOptions } from '@/api/workbenchQueries';
import { useEditorStore } from '@/state/editor/useEditorStore';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import { useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useEffect, useRef } from 'react';

/** Root lifecycle only; consumers subscribe directly to individual queries or stores. */
export function WorkbenchLifecycle({ children }: { children: ReactNode }) {
  const query = useQuery(workbenchStateOptions());
  const initialized = useRef(false);
  const unsaved = useEditorStore(store => store.hasUnsavedChanges);
  useEffect(() => {
    if (query.error && !query.data) useStatusStore.getState().setError(query.error.message);
  }, [query.error, query.data]);
  useEffect(() => {
    if (!query.data || initialized.current) return;
    initialized.current = true;
    useStatusStore.getState().setStatus(query.data.flight_mode ? '航班工作台' : '查看模式 · 点击图层要素查看详情');
  }, [query.data]);
  useEffect(() => {
    if (!unsaved) return;
    const beforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', beforeUnload);
    return () => window.removeEventListener('beforeunload', beforeUnload);
  }, [unsaved]);
  return children;
}
