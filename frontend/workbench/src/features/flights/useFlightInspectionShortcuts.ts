import { useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { useMapViewStore } from '@/state/flights/useMapViewStore';
import { useEffect, useRef, useState } from 'react';
import type { MapFlightEntry } from '@/api/types';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { inspectionNavigation, shortcut } from '@/features/shared/inspectionShortcuts';
import { useMapEntries } from '@/features/map/useMapEntries';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { showError } from '@/state/notifications/useStatusStore';
import { useMatchIssues } from '@/api/useWorkbenchQueries';
import { useMatchIssueMutation } from './useMatchIssueMutation';
import type { useFlightPanelController } from './useFlightPanelController';

type Controller = ReturnType<typeof useFlightPanelController>;
interface Queue {
  keys: string[]; tableSource: boolean; loading: boolean; active: boolean; currentKey: string | null; showAllPage: boolean; entries: Map<string, MapFlightEntry>;
  select(key: string): void; focus(key: string): void; showAll(): void; stop(): void;
  changePage(delta: -1 | 1): void;
  updateVisibility(key: string, patch: { trajectoryVisible?: boolean; pathVisible?: boolean }): void;
}
export function useFlightInspectionShortcuts(queue: Queue, controller: Controller) {
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const standActive = useStandAssignStore(store => store.active);
  const { loadFlight } = useMapEntries();
  const { updateIssues } = useMatchIssueMutation();
  const { issueKeys } = useMatchIssues();
  const busyIssue = useRef(false);
  const [editorKey, setEditorKey] = useState<string | null>(null);
  const editorTrigger = useRef<HTMLElement | null>(null);
  const keys = queue.keys;
  const category = useMapViewStore(store => store.category);
  const editorAvailable = queue.active && keys.includes(editorKey ?? '');
  useEffect(() => { if (!editorAvailable) setEditorKey(null); }, [editorAvailable]);
  const key = queue.showAllPage ? null : queue.currentKey;
  const entry = key ? queue.entries.get(key) : undefined;
  const ready = Boolean(key) && !queue.loading;
  const pin = async () => {
    if (!key || useMapLayerStore.getState().flightsLayer.entries.has(key)) return;
    try {
      const value = await loadFlight({ flight_key: key, label: entry?.label });
      if (!useMapLayerStore.getState().flightsLayer.entries.has(key)) mapActions.setFlight({ key, value });
    } catch (error) { showError(error instanceof Error ? error.message : '航班加载失败'); }
  };
  const issue = async () => {
    if (!key || busyIssue.current) return;
    busyIssue.current = true;
    const isIssue = queue.tableSource
      ? controller.displayRows.find(row => row.item.flight_key === key)?.item.is_issue
      : issueKeys.has(key);
    try { await updateIssues({ mode: isIssue ? 'remove' : 'add', keys: [key], reason: entry?.geometry.match.error }); }
    finally { busyIssue.current = false; }
  };
  const mark = (advance: boolean) => {
    if (!key) return;
    if (advance) standAssignActions.setQueued(new Set([...useStandAssignStore.getState().queuedKeys, key]));
    else standAssignActions.toggleQueued(key);
    if (advance) { const next = keys[keys.indexOf(key) + 1]; if (next) queue.select(next); }
  };
  useKeyboardShortcuts([
    ...inspectionNavigation({ ...queue, keys, currentKey: key, loading: queue.loading,
      page: queue.tableSource ? controller.catalogue?.page : 0, totalPages: queue.tableSource ? controller.catalogue?.total_pages : 0 }),
    shortcut('pin', () => void pin(), ready && !useMapLayerStore.getState().flightsLayer.entries.has(key ?? '')),
    shortcut('issue', () => void issue(), ready),
    shortcut('stand', () => {
      editorTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setEditorKey(key);
    }, ready),
    shortcut('match', () => { if (key) controller.handleRetryMatchRow(key); }, ready && !controller.confirmDialog),
    shortcut('trajectory', () => { if (key && entry) queue.updateVisibility(key, { trajectoryVisible: !entry.trajectoryVisible }); }, ready && Boolean(entry)),
    shortcut('path', () => { if (key && entry) queue.updateVisibility(key, { pathVisible: !entry.pathVisible }); }, ready && Boolean(entry?.geometry.path)),
    shortcut('mark', () => mark(false), ready && standActive), shortcut('markNext', () => mark(true), ready && standActive),
  ], { scope: 'inspection', contexts: ['flights', ...(category === 'flights' ? ['map'] : [])], enabled: queue.active && !topologyOpen });
  return {
    editorKey: editorAvailable ? editorKey : null,
    closeEditor: () => setEditorKey(null),
    restoreEditorFocus: () => { if (editorTrigger.current?.isConnected) editorTrigger.current.focus({ preventScroll: true }); },
  };
}
