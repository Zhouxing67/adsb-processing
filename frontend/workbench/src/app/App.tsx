import type { MapFlightEntry, MapRouteEntry, SelectedFeature } from '@/api/types';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from '@/components/ui/resizable';
import { Spinner } from '@/components/ui/spinner';
import { TooltipProvider } from '@/components/ui/tooltip';
import { isNodeFeature } from '@/domain/features';
import { EMPTY_MAP_HIGHLIGHT } from '@/features/map/types';
import type { GeoBounds } from '@/domain/geometry';
import { lineIntersectsBounds } from '@/domain/geometry';
import { AlgorithmDemoView } from '@/features/algorithm-demo/AlgorithmDemoView';
import { FlightPanel } from '@/features/flights/FlightPanel';
import { MapSelectionRail } from '@/features/flights/MapSelectionRail';
import { ObservationView } from '@/features/flights/ObservationView';
import { useFlightSession } from '@/features/flights/useFlightSession';
import { EditorToolOverlay } from '@/features/graph-editor/EditorToolOverlay';
import { SearchPanel } from '@/features/graph-editor/SearchPanel';
import { SourceOverlapPicker } from '@/features/graph-editor/SourceOverlapPicker';
import { ToolDock } from '@/features/graph-editor/ToolDock';
import { TopologyPanel } from '@/features/graph-editor/TopologyPanel';
import { useDeriveSourceController, useSourceEdgesLayer } from '@/features/graph-editor/useDeriveSourceController';
import { useGraphBusy } from '@/features/graph-editor/useGraphCommands';
import { useGraphEditorMachine } from '@/features/graph-editor/useGraphEditorMachine';
import { Header } from '@/features/layout/Header';
import { MapToolbar } from '@/features/layout/MapToolbar';
import { RailResizer, RestoreRailWidth } from '@/features/layout/RailResizer';
import { FlightStatusBanner, LoadingFallback, WorkspaceFooter } from '@/features/layout/WorkspaceFooter';
import { MapView } from '@/features/map/MapView';
import { RouteLibraryPanel } from '@/features/routes/RouteLibraryPanel';
import { cn } from '@/lib/utils';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { mapActions } from '@/state/map/mapActions';
import { useWorkspaceMapLayers } from '@/state/map/useMapLayerStore';
import { useObservationStore } from '@/state/map/useObservationStore';
import { showStatus } from '@/state/notifications/useStatusStore';
import { useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { type MainView } from '@/state/workbench/types';
import { navigateTo, useNavigationStore } from '@/state/workbench/useNavigationStore';
import { WorkbenchLifecycle } from '@/state/workbench/WorkbenchLifecycle';
import { useMemo } from 'react';
import { ErrorBoundary } from './ErrorBoundary';
import { useStandFocusActions } from './useStandFocusActions';
import { useWorkspaceLayout } from './useWorkspaceLayout';
import { WorkspaceRightRail } from './WorkspaceRightRail';

const EMPTY_FLIGHTS: Map<string, MapFlightEntry> = new Map();
const EMPTY_ROUTES: Map<string, MapRouteEntry> = new Map();

function Workspace() {
  const workbenchState = useWorkbenchState();
  const selectedFeature = useEditorStore(store => store.selected);
  const detailsOpen = useEditorStore(store => store.detailsOpen);
  const coverageOpen = useRouteInspectionStore(store => store.coverageOpen);
  const anomaliesOpen = useRouteInspectionStore(store => store.anomaliesOpen);
  const routeAnomalyResult = useRouteInspectionStore(store => store.routeAnomalyResult);
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
  const currentView = useNavigationStore(store => store.view);
  const topologyOpen = useEditorStore(store => store.topologyOpen);
  const editorTool = useEditorStore(store => store.tool);
  const focusFeatureRequest = useEditorStore(store => store.focusFeatureRequest);
  const observationLocation = useObservationStore(store => store.location);
  const graphBusy = useGraphBusy();
  const {
    hasMapFlights, hasMapRoutes, visibleMapFlights, visibleMapRoutes,
    flightFocusRequest, flightFitVersion, routeFocusRequest, routeFitVersion,
  } = useWorkspaceMapLayers();
  const state = workbenchState;
  const flightMode = Boolean(state?.flight_mode);
  const session = useFlightSession(flightMode);
  const editor = useGraphEditorMachine();
  const derive = useDeriveSourceController();

  const hasRightContext = Boolean(
    editor.dialog ||
      derive.preview ||
      derive.inspectedSourceId ||
      (selectedFeature && detailsOpen) ||
      coverageOpen ||
      (anomaliesOpen && routeAnomalyResult) ||
      inspectedRouteId,
  );
  const layout = useWorkspaceLayout({
    flightMode, currentView: currentView, topologyOpen: topologyOpen, hasRightContext,
    hasMapFlights, hasMapRoutes, onSelectView: navigateTo,
  });
  const {
    angleMeasureActive, setAngleMeasureActive,
    angleEdges, setAngleEdges, mapHighlight, setMapHighlight,
    reviewedClusterId, setReviewedClusterId,
    zoomLocked, setZoomLocked, graphEditing, setGraphEditing,
    algorithmDemoOpen, setAlgorithmDemoOpen, splitViews, splitView,
    splitLeftSize, draggedView, dropSide, splitterResizing, setSplitterResizing,
    leftOpen, setLeftOpen, setRightOpen, layers, setLayers,
    flightMapOverlayRoutes, setFlightMapOverlayRoutes,
    routeMapOverlayFlights, setRouteMapOverlayFlights, workspaceRef,
    dualMap, showRightRail, topologyLeft, flightLeft, shellLeft, gridTemplateColumns,
  } = layout;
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
    handleReviewCluster,
  } = useStandFocusActions({
    state,
    splitView,
    selectedFeature,
    reviewedClusterId,
    setReviewedClusterId,
    setMapHighlight,
    setRightOpen,
  });

  const selectedFeatures = useMemo(() => {
    const base = selectedFeature ? [...editor.selection, selectedFeature] : [...editor.selection];
    return angleEdges.length ? [...base, ...angleEdges] : base;
  }, [editor.selection, selectedFeature, angleEdges]);

  const highlightOverlays = reviewedCluster ? clusterHighlightOverlays : mapHighlight.overlays;

  if (!state) return <LoadingFallback />;

  const rightContent = (
    <WorkspaceRightRail
      state={state}
      editor={editor}
      derive={derive}
      inspectedSourceEdge={inspectedSourceEdge}
      sourceEdgeCount={sourceEdgesCollection?.features.length}
      reviewedCluster={reviewedCluster}
      reviewedClusterEdges={reviewedClusterEdges}
      graphEditing={graphEditing}
      splitView={splitView}
      layers={layers}
      onLayers={setLayers}
      onFocusStand={handleFocusStand}
      onFocusCluster={handleFocusCluster}
      onSelectClusterEdge={edge => editorActions.selectFeature({ value: edge, focus: true })}
      onCloseClusterReview={() => handleReviewCluster(null)}
      onOpenFlightDetail={session.openFlightDetail}
      onEnsureDualOverlay={() => {
        setRouteMapOverlayFlights(true);
        setFlightMapOverlayRoutes(true);
      }}
      onClearInspectedClusterEdges={() => setMapHighlight(EMPTY_MAP_HIGHLIGHT)}
    />
  );

  const toggleEditing = () => {
    const next = !graphEditing;
    setGraphEditing(next);
    if (!next) {
      editorActions.setTool('inspect');
      editor.reset();
    }
  };

  const handleMapFeature = (feature: SelectedFeature, clickPoint?: [number, number]) => {
    derive.clearInspectedSource();
    if (topologyOpen && angleMeasureActive) {
      if (!isNodeFeature(feature)) {
        setAngleEdges(current => {
          if (
            current.length === 1 &&
            current[0].properties.u === feature.properties.u &&
            current[0].properties.v === feature.properties.v &&
            current[0].properties.key === feature.properties.key
          ) {
            return current;
          }
          return current.length === 1 ? [current[0], feature] : [feature];
        });
      } else {
        showStatus('转角测量 · 请点击两条相连的边');
      }
      return;
    }
    void editor.handleFeature(feature, clickPoint);
  };

  const handleBoxSelect = (bounds: GeoBounds) => {
    if (editorTool === 'collapse') {
      const matchedNodes = state.nodes.features.filter(node => {
        const [lng, lat] = node.geometry.coordinates;
        return lng >= bounds.minLng && lng <= bounds.maxLng && lat >= bounds.minLat && lat <= bounds.maxLat;
      });
      editor.addCollapseNodes(matchedNodes);
      return;
    }
    const matched = state.edges.features.filter(
      edge =>
        edge.properties.aeroway === 'parking_position' &&
        lineIntersectsBounds(edge.geometry.coordinates, bounds),
    );
    editor.addClusterFeatures(matched);
  };

  const renderMapView = (kind: 'flight' | 'route', active: boolean) => {
    const isRouteMap = kind === 'route';
    const mapFlightsForKind = !dualMap
      ? visibleMapFlights
      : isRouteMap
        ? routeMapOverlayFlights
          ? visibleMapFlights
          : EMPTY_FLIGHTS
        : visibleMapFlights;
    const mapRoutesForKind = !dualMap
      ? visibleMapRoutes
      : isRouteMap
        ? visibleMapRoutes
        : flightMapOverlayRoutes
          ? visibleMapRoutes
          : EMPTY_ROUTES;
    return (
      <section
        className={cn(
          'main-view absolute inset-0 h-full w-full',
          isRouteMap ? 'route-map-view' : 'map-view',
          !active && 'hidden',
        )}
      >
        <MapView
          mapId={isRouteMap ? 'route-map' : 'map'}
          state={state}
          flights={mapFlightsForKind}
          routes={mapRoutesForKind}
          baseLayer={layers.base}
          showEdges={layers.edges}
          showSourceEdges={showSourceEdges}
          sourceEdges={sourceEdgesCollection}
          sourceEdgesInteractive={editorTool === 'derive' || editorTool === 'inspect'}
          selectedSourceEdgeId={derive.activeSourceId}
          showParking={layers.parking || editorTool === 'cluster'}
          showNodes={layers.nodes || topologyOpen || graphEditing}
          spreadRoutes={layers.spreadRoutes}
          colorByCluster={layers.colorByCluster || editorTool === 'cluster'}
          zoomLocked={zoomLocked}
          boxSelectEnabled={editorTool === 'cluster' || editorTool === 'collapse'}
          boxSelectSticky={editorTool === 'cluster' ? editor.clusterBoxSelect : editor.collapseBoxSelect}
          selected={selectedFeatures}
          highlightOverlays={highlightOverlays}
          suppressIncidentHighlight={editor.dialog?.kind === 'collapse' || Boolean(mapHighlight.suppressIncident)}
          drawPoints={editor.drawPoints}
          previewOverlays={derive.preview ? derive.previewOverlays : editor.previewOverlays}
          focusFlightRequest={!dualMap || !isRouteMap || routeMapOverlayFlights ? flightFocusRequest : null}
          focusRouteRequest={!dualMap || isRouteMap || flightMapOverlayRoutes ? routeFocusRequest : null}
          focusFeatureRequest={focusFeatureRequest}
          fitMapVersion={!dualMap || !isRouteMap || routeMapOverlayFlights ? flightFitVersion : 0}
          fitRoutesVersion={!dualMap || isRouteMap || flightMapOverlayRoutes ? routeFitVersion : 0}
          observationLocation={!isRouteMap ? observationLocation : null}
          onFeature={handleMapFeature}
          onSourceEdgeClick={derive.handleSourceEdgeClick}
          onMapClick={(lng, lat) => {
            if (!derive.handleMapClick(lng, lat)) void editor.handleMapClick(lng, lat);
          }}
          onBoxSelect={handleBoxSelect}
          onFlightClick={key => {
            setLeftOpen(true);
            mapActions.highlightFlight({ key });
          }}
          onRouteClick={routeId => {
            setLeftOpen(true);
            mapActions.highlightRoute({ routeId });
          }}
        />
        <MapToolbar
          editing={graphEditing}
          onEditing={toggleEditing}
          zoomLocked={zoomLocked}
          onToggleZoomLocked={() => setZoomLocked(value => !value)}
          dualMap={dualMap}
          mapKind={kind}
          overlayOther={isRouteMap ? routeMapOverlayFlights : flightMapOverlayRoutes}
          onToggleOverlayOther={() =>
            isRouteMap
              ? setRouteMapOverlayFlights(value => !value)
              : setFlightMapOverlayRoutes(value => !value)
          }
          spreadRoutes={layers.spreadRoutes}
          onToggleSpreadRoutes={() => setLayers(current => ({ ...current, spreadRoutes: !current.spreadRoutes }))}
        />
        {!state.flight_mode && graphEditing && (
          <ToolDock onResetSelection={() => { editor.reset(); derive.cancel(); }} />
        )}
        <SourceOverlapPicker candidates={derive.overlapCandidates} onSelect={derive.selectOverlapCandidate} onClose={derive.clearOverlaps} />
        <EditorToolOverlay
          collapseNodeIds={editor.collapseNodeIds}
          collapseBoxSelect={editor.collapseBoxSelect}
          clusterEdges={editor.clusterEdges}
          standClusters={state.stand_clusters ?? []}
          clusterBoxSelect={editor.clusterBoxSelect}
          selectionCount={editor.selection.length}
          drawAeroway={editor.drawAeroway}
          drawRef={editor.drawRef}
          onDrawAerowayChange={editor.setDrawAeroway}
          onDrawRefChange={editor.setDrawRef}
          onCollapseBoxSelectChange={editor.setCollapseBoxSelect}
          onPreviewCollapse={editor.previewCollapse}
          onClusterBoxSelectChange={editor.setClusterBoxSelect}
          onCreateCluster={editor.createCluster}
          onAssignCluster={editor.assignCluster}
          onUndoDrawPoint={editor.undoDrawPoint}
          onReset={editor.reset}
        />
      </section>
    );
  };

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
    if (view === 'map') return renderMapView('flight', true);
    if (view === 'route-map') return renderMapView('route', true);
    if (view === 'flights') {
      return (
        renderFlightPanel(true, true)
      );
    }
    if (view === 'routes') return <RouteLibraryPanel active splitView />;
    return <ObservationView key={session.detailKey} flightKey={session.detailKey} splitView />;
  };

  const tabTitle = splitView ? '拖回标签栏退出分屏，或拖到内容区切换左右分屏' : '拖到内容区左侧或右侧分屏';

  return (
    <div
      className="grid h-full w-full grid-rows-[56px_minmax(0,1fr)_34px] overflow-hidden bg-[var(--canvas)]"
      style={{ gridTemplateColumns }}
    >
      <RestoreRailWidth />
      <Header
        editing={graphEditing}
        leftOpen={leftOpen}
        rightOpen={showRightRail}
        showRightToggle={!flightMode || hasRightContext}
        onLeft={() => setLeftOpen(value => !value)}
        onRight={() => setRightOpen(value => !value)}
        onOpenAlgorithmDemo={() => setAlgorithmDemoOpen(true)}
      />

      {topologyLeft ? (
        <TopologyPanel
          angleMeasureActive={angleMeasureActive}
          angleEdges={angleEdges}
          reviewedClusterId={reviewedClusterId}
          onToggleAngleMeasure={() => {
            setAngleMeasureActive(active => {
              const next = !active;
              if (!next) setAngleEdges([]);
              else showStatus('转角测量 · 请在地图上依次点击两条相连的边');
              return next;
            });
          }}
          onClearAngleEdges={() => setAngleEdges([])}
          onSetMapHighlight={setMapHighlight}
          onReviewCluster={handleReviewCluster}
          onLoadCollapse={(nodeIds, autoPreview) => {
            setReviewedClusterId(null);
            setMapHighlight(EMPTY_MAP_HIGHLIGHT);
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
            onOpenDetail={session.openFlightDetail}
            onFocusCluster={handleFocusCluster}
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
            {!splitViews.includes('flights') && (
              renderFlightPanel(false, true)
            )}
            {!splitViews.includes('routes') && <RouteLibraryPanel active={false} splitView />}
          </>
        ) : (
          <>
            {renderMapView('flight', currentView === 'map')}
            {dualMap && renderMapView('route', currentView === 'route-map')}
            {state.flight_mode && (
              renderFlightPanel(currentView === 'flights', false)
            )}
            {state.flight_mode && <RouteLibraryPanel active={currentView === 'routes'} splitView={false} />}
            {state.flight_mode && currentView === 'observations' && <ObservationView key={session.detailKey} flightKey={session.detailKey} splitView={false} />}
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

      <SearchPanel leftOffset={shellLeft} />

      {showRightRail && (
        <div
          className={cn(
            'right-rail row-start-2 min-h-0 min-w-0 overflow-hidden border-l border-border bg-background',
            shellLeft ? 'col-start-3' : 'col-start-2',
            'max-md:fixed max-md:bottom-[34px] max-md:right-0 max-md:top-14 max-md:z-[1250] max-md:w-[min(320px,85vw)] max-md:shadow-xl',
          )}
        >
          {rightContent}
        </div>
      )}

      {shellLeft && <RailResizer side="left" />}
      {showRightRail && <RailResizer side="right" />}

      <WorkspaceFooter
        flightMode={state.flight_mode}
        shellLeft={shellLeft}
        splitView={splitView}
        draggedView={draggedView}
        dualMap={dualMap}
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

      {algorithmDemoOpen && <AlgorithmDemoView onClose={() => setAlgorithmDemoOpen(false)} />}

      {graphBusy && (
        <div className="absolute inset-0 z-[1500] grid cursor-wait place-items-center bg-background/35">
          <Spinner className="h-7 w-7" />
        </div>
      )}
    </div>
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
