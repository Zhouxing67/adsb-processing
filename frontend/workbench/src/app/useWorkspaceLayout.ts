import type { LayerSettings } from '@/features/graph-editor/Inspector';
import type { AngleMeasureEdge } from '@/features/graph-editor/TopologyPanel';
import { EMPTY_MAP_HIGHLIGHT } from '@/features/map/types';
import type { MapHighlightState } from '@/features/map/types';
import { editorActions } from '@/state/editor/useEditorStore';
import type { MainView } from '@/state/workbench/types';
import type { DragEvent } from 'react';
import { useEffect, useRef, useState } from 'react';

type SelectView = (view: MainView) => void;

interface WorkspaceLayoutOptions {
  flightMode: boolean;
  currentView: MainView;
  topologyOpen: boolean;
  hasRightContext: boolean;
  hasMapFlights: boolean;
  hasMapRoutes: boolean;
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
  hasMapFlights,
  hasMapRoutes,
  onSelectView,
}: WorkspaceLayoutOptions) {
  const [angleMeasureActive, setAngleMeasureActive] = useState(false);
  const [angleEdges, setAngleEdges] = useState<AngleMeasureEdge[]>([]);
  const [mapHighlight, setMapHighlight] = useState<MapHighlightState>(EMPTY_MAP_HIGHLIGHT);
  const [reviewedClusterId, setReviewedClusterId] = useState<number | null>(null);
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
    sourceEdges: false,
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
  const effectiveRightContext = hasRightContext || reviewedClusterId !== null;
  const showRightRail = flightMode ? rightOpen && effectiveRightContext : rightOpen;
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
      if (currentView === 'route-map') onSelectView('map');
      setSplitViews(current => (current && current.includes('route-map') ? null : current));
    }
  }, [currentView, onSelectView, dualMap]);

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
    return () => window.cancelAnimationFrame(frame);
  }, [splitView, leftOpen, showRightRail, flightMode]);

  const prevTopologyOpenRef = useRef(topologyOpen);
  useEffect(() => {
    const wasOpen = prevTopologyOpenRef.current;
    prevTopologyOpenRef.current = topologyOpen;
    if (topologyOpen) {
      setLeftOpen(true);
    } else {
      setAngleMeasureActive(false);
      setAngleEdges([]);
      setMapHighlight(EMPTY_MAP_HIGHLIGHT);
      setReviewedClusterId(null);
      if (wasOpen) {
        editorActions.selectFeature({ value: null });
      }
    }
  }, [topologyOpen]);

  useEffect(() => {
    if (effectiveRightContext) setRightOpen(true);
    else if (flightMode) setRightOpen(false);
  }, [effectiveRightContext, flightMode]);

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

  return {
    angleMeasureActive, setAngleMeasureActive,
    angleEdges, setAngleEdges, mapHighlight, setMapHighlight,
    reviewedClusterId, setReviewedClusterId,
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
