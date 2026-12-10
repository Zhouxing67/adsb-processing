import { globalShortcutRegistry } from '@/components/ui/keyboard-shortcuts-core';
import { FlightWorkspaceProvider, WorkspaceFlightPanel as FlightPanel, WorkspaceMapSelectionRail as MapSelectionRail } from '@/features/flights/FlightWorkspace';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useRouteAnomalies } from '@/state/routes/useRouteAnomalies';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from '@/components/ui/resizable';
import { Spinner } from '@/components/ui/spinner';
import { TooltipProvider } from '@/components/ui/tooltip';
import { ObservationView } from '@/features/flights/ObservationView';
import { useFlightSession } from '@/features/flights/useFlightSession';
import { GraphLeftRail } from '@/features/graph-editor/GraphLeftRail';
import { TopologyPanel } from '@/features/graph-editor/TopologyPanel';
import { useDeriveSourceController, useSourceEdgesLayer } from '@/features/graph-editor/useDeriveSourceController';
import { useGraphBusy } from '@/features/graph-editor/useGraphCommands';
import { useGraphEditorMachine } from '@/features/graph-editor/useGraphEditorMachine';
import { Header } from '@/features/layout/Header';
import { RailResizer, RestoreRailWidth } from '@/features/layout/RailResizer';
import { FlightStatusBanner, LoadingFallback, WorkspaceFooter } from '@/features/layout/WorkspaceFooter';
import { RouteWorkspaceProvider, WorkspaceRouteLibraryPanel as RouteLibraryPanel } from '@/features/routes/RouteWorkspace';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { isParkingEdgeFeature } from '@/domain/features';
import { MAP_OVERLAY_COLORS } from '@/domain/palette';
import type { MapPreviewLine } from '@/features/map/types';
import { cn } from '@/lib/utils';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { useStandPreviewStore } from '@/state/flights/useStandPreviewStore';
import { useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { type MainView } from '@/state/workbench/types';
import { navigateTo, useNavigationStore } from '@/state/workbench/useNavigationStore';
import { WorkbenchLifecycle } from '@/state/workbench/WorkbenchLifecycle';
import { useEffect, useMemo } from 'react';
import { ErrorBoundary } from './ErrorBoundary';
import { MapWorkspacePane } from './MapWorkspacePane';
import { useStandFocusActions } from './useStandFocusActions';
import { useTopologySession } from './useTopologySession';
import { useWorkspaceLayout } from './useWorkspaceLayout';
import { WorkspaceRightRail } from './WorkspaceRightRail';

function Workspace() {
  const state = useWorkbenchState();
  const selectedFeature = useEditorStore(store => store.selected);
  const detailsOpen = useEditorStore(store => store.detailsOpen);
  const coverageOpen = useRouteInspectionStore(store => store.coverageOpen);
  const anomaliesOpen = useRouteInspectionStore(store => store.anomaliesOpen);
  const routeAnomalyResult = useRouteAnomalies().data;
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
  const currentView = useNavigationStore(store => store.view);
  useEffect(() => { globalShortcutRegistry.setContext(currentView); }, [currentView]);
  const topologyOpen = useEditorStore(store => store.topologyOpen);
  const editorTool = useEditorStore(store => store.tool);
  const graphBusy = useGraphBusy();
  const flightMode = Boolean(state?.flight_mode);
  const session = useFlightSession(flightMode);
  const editor = useGraphEditorMachine();
  const derive = useDeriveSourceController();
  const topology = useTopologySession(topologyOpen);

  const hasRightContext = Boolean(
    editor.dialog ||
      derive.preview ||
      derive.inspectedSourceId ||
      (selectedFeature && detailsOpen) ||
      coverageOpen ||
      (anomaliesOpen && routeAnomalyResult) ||
      inspectedRouteId ||
      topology.reviewedClusterId !== null,
  );
  const layout = useWorkspaceLayout({
    flightMode, currentView, topologyOpen, hasRightContext,
    onSelectView: navigateTo,
  });
  const {
    zoomLocked, setZoomLocked, graphEditing, setGraphEditing,
    splitViews, splitView,
    splitLeftSize, draggedView, dropSide, splitterResizing, setSplitterResizing,
    leftOpen, setLeftOpen, setRightOpen, layers, setLayers,
    workspaceRef, showRightRail, topologyLeft, graphLeft, flightLeft, shellLeft, gridTemplateColumns,
  } = layout;
  const inspectingFlights = useFlightInspectionStore(store => store.active);
  const inspectingRoutes = useRouteTableInspectionStore(store => store.active);
  const showSourceEdges = layers.sourceEdges || editorTool === 'derive';
  const { sourceEdges: sourceEdgesCollection, inspectedSourceEdge } = useSourceEdgesLayer(
    state?.revision, showSourceEdges, derive.inspectedSourceId, derive.clearInspectedSource, derive.clearOverlaps,
  );

  const {
    reviewedCluster,
    reviewedClusterEdges,
    clusterHighlightOverlays,
    handleFocusStand,
    handleFocusCluster,
    handleInspectCluster,
    handleReviewCluster,
  } = useStandFocusActions({
    state,
    splitView,
    selectedFeature,
    reviewedClusterId: topology.reviewedClusterId,
    setReviewedClusterId: topology.setReviewedClusterId,
    setMapHighlight: topology.setMapHighlight,
    setRightOpen,
  });

  const previewStand = useStandPreviewStore(store => store.previewStand);
  const standAssignTarget = useStandAssignStore(store => (store.active ? store.targetStand : null));
  const previewStandOverlays: MapPreviewLine[] = useMemo(() => {
    const activeStand = previewStand || standAssignTarget;
    if (!activeStand || !state) return [];
    return state.edges.features
      .filter(edge => isParkingEdgeFeature(edge) && edge.properties.ref === activeStand)
      .map(edge => ({
        geometry: edge.geometry,
        color: MAP_OVERLAY_COLORS.clusterFocusEdge,
        emphasis: true,
      }));
  }, [previewStand, standAssignTarget, state]);

  const baseHighlightOverlays = reviewedCluster ? clusterHighlightOverlays : topology.mapHighlight.overlays;
  const highlightOverlays = useMemo(
    () => (previewStandOverlays.length > 0 ? [...baseHighlightOverlays, ...previewStandOverlays] : baseHighlightOverlays),
    [baseHighlightOverlays, previewStandOverlays],
  );

  if (!state) return <LoadingFallback />;

  const toggleEditing = () => {
    const next = !graphEditing;
    setGraphEditing(next);
    if (!next) {
      editorActions.setTool('inspect');
      editor.reset();
    }
  };

  const renderMapPane = (active: boolean) => (
    <MapWorkspacePane
      active={active}
      state={state}
      layers={layers}
      showSourceEdges={showSourceEdges}
      sourceEdges={sourceEdgesCollection}
      graphEditing={graphEditing}
      zoomLocked={zoomLocked}
      angleEdges={topology.angleEdges}
      highlightOverlays={highlightOverlays}
      suppressIncidentHighlight={Boolean(topology.mapHighlight.suppressIncident)}
      editor={editor}
      derive={derive}
      onToggleEditing={toggleEditing}
      onToggleZoomLocked={() => setZoomLocked(value => !value)}
      onToggleSpreadRoutes={() => setLayers(current => ({ ...current, spreadRoutes: !current.spreadRoutes }))}
      onPickAngleEdge={topology.pickAngleEdge}
      onOpenLeftRail={() => setLeftOpen(true)}
    />
  );

  const renderFlightPanel = (active: boolean, split: boolean) => (
    <FlightPanel
      tracking={session.tracking}
      progress={session.progress}
      submitMatches={session.submitMatches}
      active={active}
      splitView={split}
      activeDetailKey={session.detailKey}
      onOpenDetail={session.openFlightDetail}
    />
  );

  const renderSplitPane = (view: MainView) => {
    if (view === 'map') return renderMapPane(true);
    if (view === 'flights') return renderFlightPanel(true, true);
    if (view === 'routes') return <RouteLibraryPanel />;
    return <ObservationView key={session.detailKey} flightKey={session.detailKey} splitView />;
  };

  const tabTitle = splitView ? '拖回标签栏退出分屏，或拖到内容区切换左右分屏' : '拖到内容区左侧或右侧分屏';

  return (
    <RouteWorkspaceProvider
      active={flightMode && (inspectingRoutes || (splitViews ? splitViews.includes('routes') : currentView === 'routes'))}
      splitView={splitView} openLayout={layout.openRouteInspection}
    >
    <FlightWorkspaceProvider
      active={flightMode && (inspectingFlights || (splitViews ? splitViews.includes('flights') : currentView === 'flights'))}
      splitView={splitView} onOpenDetail={session.openFlightDetail} submitMatches={session.submitMatches}
      openLayout={layout.openFlightInspection}
    >
    <div
      className="grid h-full w-full grid-rows-[56px_minmax(0,1fr)_34px] overflow-hidden bg-[var(--canvas)]"
      style={{ gridTemplateColumns }}
    >
      <RestoreRailWidth />
      <Header
        editing={graphEditing}
        leftOpen={leftOpen}
        rightOpen={showRightRail}
        showRightToggle={hasRightContext}
        onLeft={() => setLeftOpen(value => !value)}
        onRight={() => setRightOpen(value => !value)}
      />

      {graphLeft ? (
        <GraphLeftRail
          state={state}
          layers={layers}
          onLayers={setLayers}
          sourceEdgeCount={sourceEdgesCollection?.features.length}
          activeClusterId={topology.reviewedClusterId}
          onFocusCluster={handleInspectCluster}
          angleMeasureActive={topology.angleMeasureActive}
          angleEdges={topology.angleEdges}
          onToggleAngleMeasure={topology.toggleAngleMeasure}
          onClearAngleEdges={topology.clearAngleEdges}
          onSetMapHighlight={topology.setMapHighlight}
          onReviewCluster={handleReviewCluster}
          onLoadCollapse={(nodeIds, autoPreview) => {
            topology.resetForCollapse();
            if (!graphEditing) setGraphEditing(true);
            setRightOpen(true);
            editor.loadNodesForCollapse(nodeIds, autoPreview);
          }}
        />
      ) : topologyLeft ? (
        <TopologyPanel
          angleMeasureActive={topology.angleMeasureActive}
          angleEdges={topology.angleEdges}
          reviewedClusterId={topology.reviewedClusterId}
          onToggleAngleMeasure={topology.toggleAngleMeasure}
          onClearAngleEdges={topology.clearAngleEdges}
          onSetMapHighlight={topology.setMapHighlight}
          onReviewCluster={handleReviewCluster}
          onLoadCollapse={(nodeIds, autoPreview) => {
            topology.resetForCollapse();
            if (!graphEditing) setGraphEditing(true);
            setRightOpen(true);
            editor.loadNodesForCollapse(nodeIds, autoPreview);
          }}
        />
      ) : (
        flightLeft && (
          <MapSelectionRail
            state={state}
            layers={layers}
            onLayers={setLayers}
            splitView={splitView}
            activeClusterId={topology.reviewedClusterId}
            onOpenDetail={session.openFlightDetail}
            onFocusCluster={handleInspectCluster}
            submitMatches={session.submitMatches}
          />
        )
      )}

      <main
        ref={workspaceRef}
        className={cn(
          'workspace relative z-[1] row-start-2 min-h-0 min-w-0',
          shellLeft ? 'col-start-2' : 'col-start-1',
          splitterResizing && 'splitter-resizing',
        )}
        onDragOver={layout.handleWorkspaceDragOver}
        onDragLeave={layout.handleWorkspaceDragLeave}
        onDrop={layout.dropIntoWorkspace}
      >
        {state.flight_mode && splitViews ? (
          <>
            <ResizablePanelGroup
              orientation="horizontal"
              onLayoutChanged={layout.handleSplitLayoutChange}
              className="h-full w-full"
            >
              <ResizablePanel
                id="left"
                defaultSize={`${splitLeftSize}%`}
                minSize="25%"
                maxSize="75%"
                className="workspace-pane relative h-full"
              >
                {renderSplitPane(splitViews[0])}
              </ResizablePanel>
              <ResizableHandle
                withHandle
                data-testid="workspace-split-handle"
                onPointerDown={() => setSplitterResizing(true)}
              />
              <ResizablePanel
                id="right"
                defaultSize={`${100 - splitLeftSize}%`}
                minSize="25%"
                maxSize="75%"
                className="workspace-pane relative h-full"
              >
                {renderSplitPane(splitViews[1])}
              </ResizablePanel>
            </ResizablePanelGroup>
            {!splitViews.includes('flights') && renderFlightPanel(false, true)}
          </>
        ) : (
          <>
            {renderMapPane(currentView === 'map')}
            {state.flight_mode && renderFlightPanel(currentView === 'flights', false)}
            {state.flight_mode && currentView === 'routes' && <RouteLibraryPanel />}
            {state.flight_mode && currentView === 'observations' && (
              <ObservationView key={session.detailKey} flightKey={session.detailKey} splitView={false} />
            )}
          </>
        )}

        {dropSide && (
          <div
            className={cn(
              'pointer-events-none absolute bottom-3 top-3 z-[1400] grid w-[calc(50%-18px)] place-items-center rounded-lg border-2 border-dashed border-muted-foreground bg-primary/10 text-sm font-semibold text-foreground backdrop-blur-[1px]',
              dropSide === 'left' ? 'left-3' : 'right-3',
            )}
          >
            在{dropSide === 'left' ? '左' : '右'}侧打开
          </div>
        )}

        <FlightStatusBanner flightMode={state.flight_mode} />
      </main>

      {showRightRail && (
        <div
          className={cn(
            'right-rail row-start-2 min-h-0 min-w-0 overflow-hidden border-l border-border bg-background',
            shellLeft ? 'col-start-3' : 'col-start-2',
            'max-md:fixed max-md:bottom-[34px] max-md:right-0 max-md:top-14 max-md:z-[1250] max-md:w-[min(320px,85vw)] max-md:shadow-xl',
          )}
        >
          <WorkspaceRightRail
            state={state}
            editor={editor}
            derive={derive}
            inspectedSourceEdge={inspectedSourceEdge}
            reviewedCluster={reviewedCluster}
            reviewedClusterEdges={reviewedClusterEdges}
            graphEditing={graphEditing}
            splitView={splitView}
            onFocusStand={handleFocusStand}
            onFocusCluster={handleFocusCluster}
            onSelectClusterEdge={edge => editorActions.selectFeature({ value: edge, focus: true })}
            onFocusClusterEdge={edge => editorActions.focusFeature(edge)}
            onCloseClusterReview={() => handleReviewCluster(null)}
            onOpenFlightDetail={session.openFlightDetail}
            onClearInspectedClusterEdges={topology.clearHighlight}
          />
        </div>
      )}

      {shellLeft && <RailResizer side="left" />}
      {showRightRail && <RailResizer side="right" />}

      <WorkspaceFooter
        flightMode={state.flight_mode}
        shellLeft={shellLeft}
        splitView={splitView}
        draggedView={draggedView}
        splitViews={splitViews}
        currentView={currentView}
        hasDetail={Boolean(session.detailKey)}
        tabTitle={tabTitle}
        onDragOver={event => { if (draggedView) event.preventDefault(); }}
        onDrop={layout.returnToSingleView}
        onDragStart={layout.startDrag}
        onDragEnd={layout.finishDrag}
        onSelectView={view => navigateTo(view)}
      />

      {graphBusy && (
        <div className="absolute inset-0 z-[1500] grid cursor-wait place-items-center bg-background/35">
          <Spinner className="h-7 w-7" />
        </div>
      )}
    </div>
    </FlightWorkspaceProvider>
    </RouteWorkspaceProvider>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <TooltipProvider delayDuration={300}>
        <WorkbenchLifecycle>
          <Workspace />
        </WorkbenchLifecycle>
      </TooltipProvider>
    </ErrorBoundary>
  );
}
