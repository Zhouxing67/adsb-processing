import type { InspectionNavigation } from '@/features/shared/useInspectionNavigation';
import { useObservationStore } from '@/state/map/useObservationStore';
import { useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { useMapViewStore } from '@/state/flights/useMapViewStore';
import { useEffect, useRef, useState } from 'react';
import type { MapFlightEntry } from '@/api/types';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { inspectionNavigation, shortcut } from '@/features/shared/inspectionShortcuts';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { useMatchIssues } from '@/api/useWorkbenchQueries';
import { useMatchIssueMutation } from './useMatchIssueMutation';
import { useTrajectoryOD } from './ODBackfill';
import type { useFlightPanelController } from './useFlightPanelController';

type Controller = ReturnType<typeof useFlightPanelController>;
interface Queue extends InspectionNavigation {
  entries: Map<string, MapFlightEntry>;
  updateVisibility(key: string, patch: { trajectoryVisible?: boolean; pathVisible?: boolean }): void;
}
export function useFlightInspectionShortcuts(queue: Queue, controller: Controller) {
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const standActive = useStandAssignStore(store => store.active);
  const { pinFlight } = useMapEntries();
  const { updateIssues } = useMatchIssueMutation();
  const { issueKeys } = useMatchIssues();
  const busyIssue = useRef(false);
  const [editor, setEditor] = useState<{ key: string; field: 'stand' | 'runway' } | null>(null);
  const editingPoint = useObservationStore(state => state.busy || state.targetIndex !== null);
  const editorTrigger = useRef<HTMLElement | null>(null);
  const keys = queue.keys;
  const navigationKeys = queue.navigationKeys;
  const category = useMapViewStore(store => store.category);
  const editorAvailable = queue.active && editor && keys.includes(editor.key);
  useEffect(() => { if (!editorAvailable) setEditor(null); }, [editorAvailable]);
  const key = queue.isolatedKey;
  const inNavigationScope = Boolean(key && navigationKeys.includes(key));
  const entry = key ? queue.entries.get(key) : undefined;
  const ready = Boolean(key) && !queue.loading;
  const od = useTrajectoryOD(ready && key && keys.includes(key) ? key : null, entry?.geometry.match.updated_at,
    controller.tracking || Boolean(controller.confirmDialog));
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
    if (!key || !inNavigationScope) return;
    if (advance) standAssignActions.setQueued(new Set([...useStandAssignStore.getState().queuedKeys, key]));
    else standAssignActions.toggleQueued(key);
    if (advance) { const next = navigationKeys[navigationKeys.indexOf(key) + 1]; if (next) queue.select(next); }
  };
  const openEditor = (field: 'stand' | 'runway') => {
    if (!key) return;
    editorTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setEditor({ key, field });
  };
  const navigation = inspectionNavigation(queue);
  const actions = [
    shortcut('pin', () => { if (key) void pinFlight(key, entry?.label); }, ready && !useMapLayerStore.getState().flightsLayer.entries.has(key ?? '')),
    shortcut('issue', () => void issue(), ready),
    shortcut('stand', () => openEditor('stand'), ready),
    shortcut('runway', () => openEditor('runway'), ready),
    shortcut('backfill', () => od.apply('both'), od.canApply('both')),
    shortcut('match', () => { if (key) controller.handleRetryMatchRow(key); }, ready && !controller.confirmDialog),
    shortcut('trajectory', () => { if (key && entry) queue.updateVisibility(key, { trajectoryVisible: !entry.trajectoryVisible }); }, ready && Boolean(entry)),
    shortcut('path', () => { if (key && entry) queue.updateVisibility(key, { pathVisible: !entry.pathVisible }); }, ready && Boolean(entry?.geometry.path)),
  ];
  const enabled = queue.active && !topologyOpen;
  useKeyboardShortcuts([
    ...navigation, ...actions,
    shortcut('mark', () => mark(false), ready && standActive && inNavigationScope),
    shortcut('markNext', () => mark(true), ready && standActive && inNavigationScope),
  ], { scope: 'inspection', contexts: ['flights', ...(category === 'flights' ? ['map'] : [])], enabled });
  useKeyboardShortcuts([
    ...navigation.filter(({ id }) => id === 'focus' || (!editingPoint && (id === 'previousAlt' || id === 'nextAlt'))),
    ...actions,
  ], { scope: 'inspection', contexts: ['observations'], enabled });
  return {
    od,
    editor: editorAvailable ? editor : null,
    closeEditor: () => setEditor(null),
    restoreEditorFocus: () => { if (editorTrigger.current?.isConnected) editorTrigger.current.focus({ preventScroll: true }); },
  };
}
