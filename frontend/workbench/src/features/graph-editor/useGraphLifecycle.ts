import { useEffect } from 'react';
import { useEditorStore } from '@/state/editor/useEditorStore';

export function useGraphLifecycle() {
  const unsaved = useEditorStore(store => store.hasUnsavedChanges);
  useEffect(() => {
    if (!unsaved) return;
    const beforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', beforeUnload);
    return () => window.removeEventListener('beforeunload', beforeUnload);
  }, [unsaved]);
  return unsaved;
}
