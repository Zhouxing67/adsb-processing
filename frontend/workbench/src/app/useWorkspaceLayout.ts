import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import type { LayerSettings } from '@/features/surface/Inspector';
import type { MainView } from '@/state/workbench/types';
import type { DragEvent } from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';

const HEADER_HIDDEN_KEY = 'airport-workbench.header-hidden';

type SelectView = (view: MainView) => void;
interface WorkspaceLayoutOptions {
  topologyOpen: boolean;
}

/** Common shell state; workflow-specific hooks below add only their own transitions. */
export function useWorkspaceLayout({ topologyOpen }: WorkspaceLayoutOptions) {
  const [headerHidden, setHeaderHidden] = useState(() => {
    try { return localStorage.getItem(HEADER_HIDDEN_KEY) === 'true'; }
    catch { return false; }
  });
  useKeyboardShortcuts([shortcut('toggleHeader', () => setHeaderHidden(hidden => !hidden))], { scope: 'global' });
  useEffect(() => {
    try { localStorage.setItem(HEADER_HIDDEN_KEY, String(headerHidden)); }
    catch { /* Keep the toggle usable when storage is unavailable. */ }
  }, [headerHidden]);
  const [zoomLocked, setZoomLocked] = useState(false);
  const [leftOpen, setLeftOpen] = useState(true);
  const [layers, setLayers] = useState<LayerSettings>({
    base: 'none',
    taxiways: true,
    runways: true,
    runwayInterfaces: false,
    runwayLabels: true,
    sourceEdges: false,
    parking: true,
    standLabels: false,
    intermediateNodes: false,
    spreadRoutes: true,
    colorByCluster: false,
  });

  useEffect(() => { if (topologyOpen) setLeftOpen(true); }, [topologyOpen]);
  return { headerHidden, zoomLocked, setZoomLocked, leftOpen, setLeftOpen, layers, setLayers };
}

export function useRailLayout({ headerHidden, leftOpen }: ReturnType<typeof useWorkspaceLayout>, context: string | null) {
  const [collapsed, setCollapsed] = useState<string | null>(null);
  // A collapse belongs only to the current inspection, never to the next selection.
  useEffect(() => { setCollapsed(null); }, [context]);
  const showRightRail = context !== null && context !== collapsed;
  const toggleRight = () => setCollapsed(showRightRail ? context : null);
  const gridTemplateColumns = leftOpen && showRightRail
    ? 'var(--left-sidebar-width, var(--sidebar-width)) minmax(0, 1fr) var(--right-sidebar-width, var(--sidebar-width))'
    : leftOpen ? 'var(--left-sidebar-width, var(--sidebar-width)) minmax(0, 1fr)'
      : showRightRail ? 'minmax(0, 1fr) var(--right-sidebar-width, var(--sidebar-width))' : 'minmax(0, 1fr)';
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
    return () => window.cancelAnimationFrame(frame);
  }, [headerHidden, leftOpen, showRightRail]);
  return { showRightRail, toggleRight, gridTemplateColumns };
}

export function useGraphWorkspaceLayout(options: WorkspaceLayoutOptions) {
  const shell = useWorkspaceLayout(options);
  const [graphEditing, setGraphEditing] = useState(false);
  return { ...shell, graphEditing, setGraphEditing };
}

function readSplitLeftSize(): number {
  try {
    const value = Number(localStorage.getItem('airport-workbench.map-split-width'));
    return value >= 25 && value <= 75 ? value : 50;
  } catch {
    return 50;
  }
}

export function useFlightWorkspaceLayout({ currentView, onSelectView, inspectedRouteId, ...options }:
  WorkspaceLayoutOptions & { currentView: MainView; inspectedRouteId?: string | null; onSelectView: SelectView }) {
  const shell = useWorkspaceLayout(options);
  const { setLeftOpen } = shell;
  const [splitViews, setSplitViews] = useState<[MainView, MainView] | null>(null);
  const [splitLeftSize, setSplitLeftSize] = useState(readSplitLeftSize);
  const [draggedView, setDraggedView] = useState<MainView | null>(null);
  const [dropSide, setDropSide] = useState<'left' | 'right' | null>(null);
  const [splitterResizing, setSplitterResizing] = useState(false);
  const splitView = splitViews !== null;
  const [supportDetail, setSupportDetail] = useState<{ routeId: string; flightKey: string } | null>(null);
  const routesVisible = splitViews ? splitViews.includes('routes') : currentView === 'routes';
  const supportObservation = routesVisible && supportDetail && supportDetail.routeId === inspectedRouteId
    && !splitViews?.includes('observations') ? supportDetail.flightKey : null;
  useEffect(() => {
    if (supportDetail && supportDetail.routeId !== inspectedRouteId) setSupportDetail(null);
  }, [inspectedRouteId, supportDetail]);
  const openSupportObservation = (flightKey: string) => {
    if (!inspectedRouteId) return;
    if (splitViews?.includes('observations')) {
      setSplitViews(splitViews[0] === 'routes' ? ['routes', 'map'] : ['map', 'routes']);
    }
    setSupportDetail({ routeId: inspectedRouteId, flightKey });
    onSelectView('routes');
  };
  const closeSupportObservation = () => setSupportDetail(null);

  const topologyLeft = shell.leftOpen && options.topologyOpen;
  const flightLeft = shell.leftOpen && !options.topologyOpen;
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
    return () => window.cancelAnimationFrame(frame);
  }, [splitView]);
  useEffect(() => {
    if (!splitViews || splitViews.includes(currentView)) return;
    setSplitViews(current => {
      if (!current || current.includes(currentView)) return current;
      const [left, right] = current;
      return left === 'map' ? [left, currentView] : right === 'map' ? [currentView, right] : [left, currentView];
    });
  }, [currentView, splitViews]);

  useEffect(() => {
    if (!splitView) setSplitterResizing(false);
  }, [splitView]);

  useEffect(() => {
    if (!splitterResizing) return;
    const stop = () => setSplitterResizing(false);
    window.addEventListener('pointerup', stop);
    window.addEventListener('pointercancel', stop);
    return () => {
      window.removeEventListener('pointerup', stop);
      window.removeEventListener('pointercancel', stop);
    };
  }, [splitterResizing]);

  const startDrag = (event: DragEvent, view: MainView) => {
    setDraggedView(view);
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', view);
  };

  const finishDrag = () => {
    setDraggedView(null);
    setDropSide(null);
  };

  const dropIntoWorkspace = (event: DragEvent<HTMLElement>) => {
    if (!draggedView) return;
    event.preventDefault();
    const rect = event.currentTarget.getBoundingClientRect();
    const side = event.clientX < rect.left + rect.width / 2 ? 'left' : 'right';
    setSplitViews(current => {
      if (current) {
        const [left, right] = current;
        if (side === 'left') return draggedView === right ? [right, left] : [draggedView, right];
        return draggedView === left ? [right, left] : [left, draggedView];
      }
      const other: MainView = currentView !== draggedView ? currentView : draggedView === 'map' ? 'flights' : 'map';
      return side === 'left' ? [draggedView, other] : [other, draggedView];
    });
    onSelectView(draggedView);
    finishDrag();
  };

  const returnToSingleView = (event: DragEvent) => {
    if (!draggedView) return;
    event.preventDefault();
    setSplitViews(null);
    onSelectView(draggedView);
    finishDrag();
  };

  const handleSplitLayoutChange = (layout: Record<string, number>) => {
    const next = layout.left;
    if (typeof next !== 'number' || !Number.isFinite(next) || next < 25 || next > 75) return;
    setSplitLeftSize(next);
    try {
      localStorage.setItem('airport-workbench.map-split-width', String(next));
    } catch {
      /* storage is optional */
    }
  };

  const handleWorkspaceDragOver = (event: DragEvent<HTMLElement>) => {
    if (!draggedView) return;
    event.preventDefault();
    const rect = event.currentTarget.getBoundingClientRect();
    setDropSide(event.clientX < rect.left + rect.width / 2 ? 'left' : 'right');
  };

  const handleWorkspaceDragLeave = (event: DragEvent<HTMLElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget as Node)) setDropSide(null);
  };

  const previousLayout = useRef<{ view: MainView; panes: typeof splitViews }>({ view: 'flights', panes: null });
  useEffect(() => {
    if (currentView !== 'observations' && !splitViews?.includes('observations')) {
      previousLayout.current = { view: currentView, panes: splitViews };
    }
  }, [currentView, splitViews]);
  const closeObservation = () => {
    setSplitViews(previousLayout.current.panes);
    onSelectView(previousLayout.current.view);
  };

  const openObservation = useCallback(() => {
    setSplitViews(current => current?.includes('observations') ? current
      : current?.[1] === 'map' ? ['observations', 'map'] : ['map', 'observations']);
    onSelectView('observations');
  }, [onSelectView]);

  const openFlightInspection = useCallback(() => {
    setSplitViews(['map', 'flights']);
    setLeftOpen(true);
    onSelectView('flights');
  }, [onSelectView, setLeftOpen]);

  const revealRoutes = useCallback((showMap = false) => {
    if (showMap && !splitViews?.includes('map')) {
      setSplitViews(splitViews?.[0] === 'routes' ? ['routes', 'map'] : ['map', 'routes']);
    } else if (currentView === 'map' && !splitViews) setSplitViews(['map', 'routes']);
    onSelectView('routes');
  }, [currentView, onSelectView, splitViews]);

  const openRouteInspection = useCallback(() => {
    setSplitViews(['map', 'routes']);
    setLeftOpen(true);
    onSelectView('routes');
  }, [onSelectView, setLeftOpen]);

  return { ...shell, splitViews, splitView, splitLeftSize, draggedView, dropSide,
    splitterResizing, setSplitterResizing, topologyLeft, flightLeft,
    revealRoutes, supportObservation, openSupportObservation, closeSupportObservation,
    openObservation, closeObservation, openFlightInspection, openRouteInspection, startDrag, finishDrag,
    dropIntoWorkspace, returnToSingleView, handleSplitLayoutChange,
    handleWorkspaceDragOver, handleWorkspaceDragLeave };
}
