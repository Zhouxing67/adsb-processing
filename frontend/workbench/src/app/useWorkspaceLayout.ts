import type { LayerSettings } from '@/features/graph-editor/Inspector';
import type { MainView } from '@/state/workbench/types';
import type { DragEvent } from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useObservationStore } from '@/state/map/useObservationStore';

type SelectView = (view: MainView) => void;

interface WorkspaceLayoutOptions {
  flightMode: boolean;
  currentView: MainView;
  topologyOpen: boolean;
  hasRightContext: boolean;
  onSelectView: SelectView;
}

function readSplitLeftSize(): number {
  try {
    const value = Number(localStorage.getItem('airport-workbench.map-split-width'));
    return value >= 25 && value <= 75 ? value : 50;
  } catch {
    return 50;
  }
}

export function useWorkspaceLayout({
  flightMode,
  currentView,
  topologyOpen,
  hasRightContext,
  onSelectView,
}: WorkspaceLayoutOptions) {
  const [zoomLocked, setZoomLocked] = useState(false);
  const [graphEditing, setGraphEditing] = useState(false);
  const [splitViews, setSplitViews] = useState<[MainView, MainView] | null>(null);
  const observationFocus = useObservationStore(store => store.focusSequence);
  useEffect(() => {
    if (!observationFocus) return;
    setSplitViews(current => current?.includes('observations') ? current
      : current?.[1] === 'map' ? ['observations', 'map'] : ['map', 'observations']);
    onSelectView('observations');
  }, [observationFocus, onSelectView]);
  const [splitLeftSize, setSplitLeftSize] = useState(readSplitLeftSize);
  const [draggedView, setDraggedView] = useState<MainView | null>(null);
  const [dropSide, setDropSide] = useState<'left' | 'right' | null>(null);
  const [splitterResizing, setSplitterResizing] = useState(false);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [layers, setLayers] = useState<LayerSettings>({
    base: 'none',
    taxiways: true,
    runways: true,
    runwayInterfaces: false,
    sourceEdges: false,
    parking: true,
    standLabels: false,
    intermediateNodes: false,
    spreadRoutes: true,
    colorByCluster: false,
  });
  const workspaceRef = useRef<HTMLElement>(null);

  const splitView = splitViews !== null;
  const showRightRail = rightOpen && hasRightContext;
  const topologyLeft = flightMode && leftOpen && topologyOpen;
  const graphLeft = !flightMode && leftOpen;
  const flightLeft = flightMode && leftOpen && !topologyLeft;
  const shellLeft = topologyLeft || flightLeft || graphLeft;
  const gridTemplateColumns =
    shellLeft && showRightRail
      ? 'var(--left-sidebar-width, var(--sidebar-width)) minmax(0, 1fr) var(--right-sidebar-width, var(--sidebar-width))'
      : shellLeft
        ? 'var(--left-sidebar-width, var(--sidebar-width)) minmax(0, 1fr)'
        : showRightRail
          ? 'minmax(0, 1fr) var(--right-sidebar-width, var(--sidebar-width))'
          : 'minmax(0, 1fr)';

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
    return () => window.cancelAnimationFrame(frame);
  }, [splitView, leftOpen, showRightRail, flightMode]);

  useEffect(() => {
    if (topologyOpen) setLeftOpen(true);
  }, [topologyOpen]);

  useEffect(() => {
    setRightOpen(hasRightContext);
  }, [hasRightContext]);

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

  const openFlightInspection = useCallback(() => {
    setSplitViews(['map', 'flights']);
    setLeftOpen(true);
    onSelectView('flights');
  }, [onSelectView]);

  const openRouteInspection = useCallback(() => {
    setSplitViews(['map', 'routes']);
    setLeftOpen(true);
    onSelectView('routes');
  }, [onSelectView]);

  return {
    zoomLocked, setZoomLocked, graphEditing, setGraphEditing,
    splitViews, splitView,
    splitLeftSize, draggedView, dropSide, splitterResizing, setSplitterResizing,
    leftOpen, setLeftOpen, rightOpen, setRightOpen, layers, setLayers,
    workspaceRef, showRightRail, topologyLeft, graphLeft, flightLeft, shellLeft, gridTemplateColumns,
    openFlightInspection, openRouteInspection, startDrag, finishDrag, dropIntoWorkspace, returnToSingleView,
    handleSplitLayoutChange, handleWorkspaceDragOver, handleWorkspaceDragLeave,
  };
}
