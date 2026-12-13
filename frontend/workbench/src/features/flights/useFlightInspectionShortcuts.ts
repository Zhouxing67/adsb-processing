import type { InspectionNavigation } from '@/features/shared/useInspectionNavigation';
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
  const [editorKey, setEditorKey] = useState<string | null>(null);
  const editorTrigger = useRef<HTMLElement | null>(null);
  const keys = queue.keys;
  const category = useMapViewStore(store => store.category);
  const editorAvailable = queue.active && keys.includes(editorKey ?? '');
  useEffect(() => { if (!editorAvailable) setEditorKey(null); }, [editorAvailable]);
  const key = queue.isolatedKey;
  const entry = key ? queue.entries.get(key) : undefined;
  const ready = Boolean(key) && !queue.loading;
  const od = useTrajectoryOD(ready && key && keys.includes(key) ? key : null, entry?.geometry.match.updated_at,
    controller.decode, controller.tracking || Boolean(controller.confirmDialog));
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
    ...inspectionNavigation(queue),
    shortcut('pin', () => { if (key) void pinFlight(key, entry?.label); }, ready && !useMapLayerStore.getState().flightsLayer.entries.has(key ?? '')),
    shortcut('issue', () => void issue(), ready),
    shortcut('stand', () => {
      editorTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setEditorKey(key);
    }, ready),
    shortcut('decode', od.decode, od.canDecode),
    shortcut('backfill', () => od.apply('both'), od.canApply('both')),
    shortcut('match', () => { if (key) controller.handleRetryMatchRow(key); }, ready && !controller.confirmDialog),
    shortcut('trajectory', () => { if (key && entry) queue.updateVisibility(key, { trajectoryVisible: !entry.trajectoryVisible }); }, ready && Boolean(entry)),
    shortcut('path', () => { if (key && entry) queue.updateVisibility(key, { pathVisible: !entry.pathVisible }); }, ready && Boolean(entry?.geometry.path)),
    shortcut('mark', () => mark(false), ready && standActive), shortcut('markNext', () => mark(true), ready && standActive),
  ], { scope: 'inspection', contexts: ['flights', ...(category === 'flights' ? ['map'] : [])], enabled: queue.active && !topologyOpen });
  return {
    od,
    editorKey: editorAvailable ? editorKey : null,
    closeEditor: () => setEditorKey(null),
    restoreEditorFocus: () => { if (editorTrigger.current?.isConnected) editorTrigger.current.focus({ preventScroll: true }); },
  };
}
