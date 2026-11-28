import { useEffect, useRef, useState } from 'react';
import type { DragEvent } from 'react';
import type { LayerSettings } from '@/features/graph-editor/Inspector';
import type { AngleMeasureEdge } from '@/features/graph-editor/TopologyPanel';
import type { MainView } from './WorkbenchContext';

type ViewDispatch = (action: { type: 'view'; value: MainView } | { type: 'status'; value: string }) => void;

interface WorkspaceLayoutOptions {
  flightMode: boolean;
  currentView: MainView;
  topologyOpen: boolean;
  hasRightContext: boolean;
  hasMapFlights: boolean;
  hasMapRoutes: boolean;
  error: string;
  status: string;
  dispatch: ViewDispatch;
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
  hasMapFlights,
  hasMapRoutes,
  error,
  status,
  dispatch,
}: WorkspaceLayoutOptions) {
  const [splitValidation, setSplitValidation] = useState(false);
  const [angleMeasureActive, setAngleMeasureActive] = useState(false);
  const [angleEdges, setAngleEdges] = useState<AngleMeasureEdge[]>([]);
  const [inspectedClusterEdges, setInspectedClusterEdges] = useState<AngleMeasureEdge[]>([]);
  const [zoomLocked, setZoomLocked] = useState(false);
  const [graphEditing, setGraphEditing] = useState(false);
  const [algorithmDemoOpen, setAlgorithmDemoOpen] = useState(false);
  const [splitViews, setSplitViews] = useState<[MainView, MainView] | null>(null);
  const [splitLeftSize, setSplitLeftSize] = useState(readSplitLeftSize);
  const [draggedView, setDraggedView] = useState<MainView | null>(null);
  const [dropSide, setDropSide] = useState<'left' | 'right' | null>(null);
  const [splitterResizing, setSplitterResizing] = useState(false);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [layers, setLayers] = useState<LayerSettings>({
    base: 'none',
    edges: true,
    parking: true,
    nodes: false,
    spreadRoutes: true,
    colorByCluster: false,
  });
  const [flightMapOverlayRoutes, setFlightMapOverlayRoutes] = useState(false);
  const [routeMapOverlayFlights, setRouteMapOverlayFlights] = useState(false);
  const workspaceRef = useRef<HTMLElement>(null);

  const splitView = splitViews !== null;
  const dualMap = flightMode && hasMapFlights && hasMapRoutes;
  const showRightRail = flightMode ? rightOpen && hasRightContext : rightOpen;
  const topologyLeft = leftOpen && topologyOpen;
  const flightLeft = flightMode && leftOpen && !topologyLeft;
  const shellLeft = topologyLeft || flightLeft;
  const gridTemplateColumns =
    shellLeft && showRightRail
      ? 'var(--left-sidebar-width, var(--sidebar-width)) minmax(0, 1fr) var(--right-sidebar-width, var(--sidebar-width))'
      : shellLeft
        ? 'var(--left-sidebar-width, var(--sidebar-width)) minmax(0, 1fr)'
        : showRightRail
          ? 'minmax(0, 1fr) var(--right-sidebar-width, var(--sidebar-width))'
          : 'minmax(0, 1fr)';

  useEffect(() => {
    if (!dualMap) {
      if (currentView === 'route-map') dispatch({ type: 'view', value: 'map' });
      setSplitViews(current => (current && current.includes('route-map') ? null : current));
    }
  }, [currentView, dispatch, dualMap]);

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
    return () => window.cancelAnimationFrame(frame);
  }, [splitView, leftOpen, showRightRail, flightMode]);

  useEffect(() => {
    if (topologyOpen) {
      setLeftOpen(true);
    } else {
      setAngleMeasureActive(false);
      setAngleEdges([]);
      setInspectedClusterEdges([]);
    }
  }, [topologyOpen]);

  useEffect(() => {
    if (hasRightContext) setRightOpen(true);
    else if (flightMode) setRightOpen(false);
  }, [hasRightContext, flightMode]);

  useEffect(() => {
    if (!flightMode || error || !status || status === '航班工作台') return;
    const timer = window.setTimeout(() => dispatch({ type: 'status', value: '航班工作台' }), 3500);
    return () => window.clearTimeout(timer);
  }, [dispatch, error, flightMode, status]);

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

  useEffect(() => {
    const target = workspaceRef.current;
    if (!target || !splitView) return;
    const observer = new ResizeObserver(entries => {
      const width = entries[0]?.contentRect.width ?? 0;
      if (width > 0 && width < 640) {
        setSplitViews(null);
        setSplitterResizing(false);
      }
    });
    observer.observe(target);
    return () => observer.disconnect();
  }, [splitView]);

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
    dispatch({ type: 'view', value: draggedView });
    finishDrag();
  };

  const returnToSingleView = (event: DragEvent) => {
    if (!draggedView) return;
    event.preventDefault();
    setSplitViews(null);
    dispatch({ type: 'view', value: draggedView });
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

  return {
    splitValidation, setSplitValidation, angleMeasureActive, setAngleMeasureActive,
    angleEdges, setAngleEdges, inspectedClusterEdges, setInspectedClusterEdges,
    zoomLocked, setZoomLocked, graphEditing, setGraphEditing,
    algorithmDemoOpen, setAlgorithmDemoOpen, splitViews, splitView,
    splitLeftSize, draggedView, dropSide, splitterResizing, setSplitterResizing,
    leftOpen, setLeftOpen, rightOpen, setRightOpen, layers, setLayers,
    flightMapOverlayRoutes, setFlightMapOverlayRoutes,
    routeMapOverlayFlights, setRouteMapOverlayFlights, workspaceRef,
    dualMap, showRightRail, topologyLeft, flightLeft, shellLeft, gridTemplateColumns,
    startDrag, finishDrag, dropIntoWorkspace, returnToSingleView,
    handleSplitLayoutChange, handleWorkspaceDragOver, handleWorkspaceDragLeave,
  };
}
