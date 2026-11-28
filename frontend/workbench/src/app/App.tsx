import { useMemo } from 'react';
import { useShallow } from 'zustand/react/shallow';
import { X } from 'lucide-react';
import type { MapFlightEntry, MapRouteEntry, SelectedFeature } from '@/api/types';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from '@/components/ui/resizable';
import { Spinner } from '@/components/ui/spinner';
import { TooltipProvider } from '@/components/ui/tooltip';
import { isNodeFeature, isParkingEdgeFeature, isSameEdge } from '@/domain/features';
import { lineIntersectsBounds } from '@/domain/geometry';
import type { GeoBounds } from '@/domain/geometry';
import { AlgorithmDemoView } from '@/features/algorithm-demo/AlgorithmDemoView';
import { FlightPanel } from '@/features/flights/FlightPanel';
import { MapSelectionRail } from '@/features/flights/MapSelectionRail';
import { ObservationView } from '@/features/flights/ObservationView';
import { useFlightSession } from '@/features/flights/useFlightSession';
import { RouteCoveragePanel } from '@/features/routes/RouteCoveragePanel';
import { RouteLibraryPanel } from '@/features/routes/RouteLibraryPanel';
import { EditorToolOverlay } from '@/features/graph-editor/EditorToolOverlay';
import { FeatureDetails } from '@/features/graph-editor/FeatureDetails';
import { GraphDialog } from '@/features/graph-editor/GraphDialog';
import { Inspector } from '@/features/graph-editor/Inspector';
import { SearchPanel } from '@/features/graph-editor/SearchPanel';
import { ToolDock } from '@/features/graph-editor/ToolDock';
import { TopologyPanel } from '@/features/graph-editor/TopologyPanel';
import type { AngleMeasureEdge } from '@/features/graph-editor/TopologyPanel';
import { useGraphEditorMachine } from '@/features/graph-editor/useGraphEditorMachine';
import { Header } from '@/features/layout/Header';
import { MapToolbar } from '@/features/layout/MapToolbar';
import { RailResizer, RestoreRailWidth } from '@/features/layout/RailResizer';
import { WorkspaceFooter } from '@/features/layout/WorkspaceFooter';
import { MapView } from '@/features/map/MapView';
import { cn } from '@/lib/utils';
import { ErrorBoundary } from './ErrorBoundary';
import { WorkbenchProvider, useWorkbench, type MainView } from './WorkbenchContext';
import { useMapLayerStore } from './useMapLayerStore';
import { useWorkspaceLayout } from './useWorkspaceLayout';

const EMPTY_FLIGHTS: Map<string, MapFlightEntry> = new Map();
const EMPTY_ROUTES: Map<string, MapRouteEntry> = new Map();

function Workspace() {
  const wb = useWorkbench();
  const { flightsLayer, routesLayer } = useMapLayerStore(useShallow(store => ({ flightsLayer: store.flightsLayer, routesLayer: store.routesLayer })));
  const state = wb.state;
  const flightMode = Boolean(state?.flight_mode);
  const session = useFlightSession(flightMode);
  const editor = useGraphEditorMachine();
  const dispatch = wb.dispatch;
  const hasRightContext = Boolean(editor.dialog || (wb.selected && wb.detailsOpen) || wb.coverageOpen);
  const layout = useWorkspaceLayout({
    flightMode, currentView: wb.view, topologyOpen: wb.topologyOpen, hasRightContext,
    hasMapFlights: flightsLayer.entries.size > 0, hasMapRoutes: routesLayer.entries.size > 0,
    error: wb.error, status: wb.status, dispatch,
  });
  const {
    splitValidation, setSplitValidation, angleMeasureActive, setAngleMeasureActive,
    angleEdges, setAngleEdges, inspectedClusterEdges, setInspectedClusterEdges,
    zoomLocked, setZoomLocked, graphEditing, setGraphEditing,
    algorithmDemoOpen, setAlgorithmDemoOpen, splitViews, splitView,
    splitLeftSize, draggedView, dropSide, splitterResizing, setSplitterResizing,
    leftOpen, setLeftOpen, setRightOpen, layers, setLayers,
    flightMapOverlayRoutes, setFlightMapOverlayRoutes,
    routeMapOverlayFlights, setRouteMapOverlayFlights, workspaceRef,
    dualMap, showRightRail, topologyLeft, flightLeft, shellLeft, gridTemplateColumns,
  } = layout;

  const visibleMapFlights = useMemo(() => {
    if (!flightsLayer.visible) return EMPTY_FLIGHTS;
    if (flightsLayer.isolatedKey && flightsLayer.entries.has(flightsLayer.isolatedKey)) {
      return new Map([[flightsLayer.isolatedKey, flightsLayer.entries.get(flightsLayer.isolatedKey)!]]);
    }
    return flightsLayer.entries;
  }, [flightsLayer]);

  const visibleMapRoutes = useMemo(() => {
    if (!routesLayer.visible) return EMPTY_ROUTES;
    if (routesLayer.isolatedKey && routesLayer.entries.has(routesLayer.isolatedKey)) {
      return new Map([[routesLayer.isolatedKey, routesLayer.entries.get(routesLayer.isolatedKey)!]]);
    }
    return routesLayer.entries;
  }, [routesLayer]);

  const selectedFeatures = useMemo(() => {
    const base = wb.selected ? [...editor.selection, wb.selected] : [...editor.selection];
    const withAngles = angleEdges.length ? [...base, ...angleEdges] : base;
    return inspectedClusterEdges.length ? [...withAngles, ...inspectedClusterEdges] : withAngles;
  }, [editor.selection, wb.selected, angleEdges, inspectedClusterEdges]);

  if (!state) {
    return (
      <main className="grid h-full w-full place-items-center bg-[var(--canvas)] text-[13px] text-muted-foreground">
        {wb.error || '正在载入工作台…'}
      </main>
    );
  }

  const focusEdgesOnMap = (matchedEdges: AngleMeasureEdge[], statusText: string) => {
    setInspectedClusterEdges(matchedEdges);
    if (matchedEdges.length > 0) {
      wb.dispatch({ type: 'selected', value: matchedEdges[0], focus: true });
      if (!splitView) wb.dispatch({ type: 'view', value: 'map' });
    }
    wb.dispatch({ type: 'status', value: statusText });
  };

  const handleFocusStand = (standRef: string) => {
    const matched = state.edges.features.filter(
      edge => isParkingEdgeFeature(edge) && edge.properties.ref === standRef,
    );
    focusEdgesOnMap(
      matched,
      matched.length ? `已在地图定位机位 ${standRef}` : `图上未找到机位 ${standRef} 对应的边`,
    );
  };

  const handleFocusCluster = (clusterId: number) => {
    const cluster = (state.stand_clusters ?? []).find(item => item.c_id === clusterId);
    if (!cluster) return;
    const matched = state.edges.features.filter(edge =>
      cluster.stands.some(standEdge => isSameEdge(edge.properties, standEdge)),
    );
    focusEdgesOnMap(
      matched,
      matched.length
        ? `已在地图高亮机位组 #${clusterId}（${matched.length} 条机位边）`
        : `机位组 #${clusterId} 在当前图上没有匹配的机位边`,
    );
  };

  const rightContent = editor.dialog ? (
    <GraphDialog
      dialog={editor.dialog}
      onClose={editor.reset}
      onPreview={editor.setPreviewOverlays}
      onConfirm={editor.confirmDialog}
      onMergeCandidate={editor.previewMerge}
    />
  ) : wb.coverageOpen ? (
    <RouteCoveragePanel
      onFocusStand={handleFocusStand}
      onFocusCluster={handleFocusCluster}
      onClose={() => {
        setInspectedClusterEdges([]);
        wb.dispatch({ type: 'panel', panel: 'coverageOpen', value: false });
      }}
    />
  ) : wb.selected && wb.detailsOpen ? (
    <FeatureDetails />
  ) : (
    <Inspector state={state} layers={layers} onLayers={setLayers} />
  );

  const toggleEditing = () => {
    const next = !graphEditing;
    setGraphEditing(next);
    if (!next) {
      wb.dispatch({ type: 'tool', value: 'inspect' });
      editor.reset();
    }
  };

  const handleMapFeature = (feature: SelectedFeature, clickPoint?: [number, number]) => {
    if (wb.topologyOpen && angleMeasureActive) {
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
        wb.dispatch({ type: 'status', value: '转角测量 · 请点击两条相连的边' });
      }
      return;
    }
    void editor.handleFeature(feature, clickPoint);
  };

  const handleBoxSelect = (bounds: GeoBounds) => {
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
          splitValidation={splitValidation}
          baseLayer={layers.base}
          showEdges={layers.edges}
          showParking={layers.parking || wb.tool === 'cluster'}
          showNodes={layers.nodes || wb.topologyOpen || graphEditing}
          spreadRoutes={layers.spreadRoutes}
          colorByCluster={layers.colorByCluster || wb.tool === 'cluster'}
          zoomLocked={zoomLocked}
          boxSelectEnabled={wb.tool === 'cluster'}
          boxSelectSticky={editor.clusterBoxSelect}
          selected={selectedFeatures}
          drawPoints={editor.drawPoints}
          previewOverlays={editor.previewOverlays}
          focusFlightRequest={!dualMap || !isRouteMap || routeMapOverlayFlights ? flightsLayer.focusRequest : null}
          focusRouteRequest={!dualMap || isRouteMap || flightMapOverlayRoutes ? routesLayer.focusRequest : null}
          focusFeatureRequest={wb.focusFeatureRequest}
          fitMapVersion={!dualMap || !isRouteMap || routeMapOverlayFlights ? flightsLayer.fitVersion : 0}
          fitRoutesVersion={!dualMap || isRouteMap || flightMapOverlayRoutes ? routesLayer.fitVersion : 0}
          observationLocation={!isRouteMap ? wb.observationLocation : null}
          onFeature={handleMapFeature}
          onMapClick={editor.handleMapClick}
          onBoxSelect={handleBoxSelect}
          onFlightClick={key => {
            setLeftOpen(true);
            wb.dispatch({ type: 'highlight-flight', key });
          }}
          onRouteClick={routeId => {
            setLeftOpen(true);
            wb.dispatch({ type: 'highlight-route', routeId });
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
        {!state.flight_mode && graphEditing && <ToolDock />}
        <EditorToolOverlay
          revision={state.revision}
          mergeNodeIds={editor.mergeNodeIds}
          clusterEdges={editor.clusterEdges}
          standClusters={state.stand_clusters ?? []}
          clusterBoxSelect={editor.clusterBoxSelect}
          selectionCount={editor.selection.length}
          drawAeroway={editor.drawAeroway}
          drawRef={editor.drawRef}
          onDrawAerowayChange={editor.setDrawAeroway}
          onDrawRefChange={editor.setDrawRef}
          onClusterBoxSelectChange={editor.setClusterBoxSelect}
          onOpenMergeCandidates={editor.openMergeCandidates}
          onPreviewMerge={editor.previewMerge}
          onCreateCluster={editor.createCluster}
          onAssignCluster={editor.assignCluster}
          onUndoDrawPoint={editor.undoDrawPoint}
          onReset={editor.reset}
        />
      </section>
    );
  };

  const renderSplitPane = (view: MainView) => {
    if (view === 'map') return renderMapView('flight', true);
    if (view === 'route-map') return renderMapView('route', true);
    if (view === 'flights') {
      return (
        <FlightPanel
          tracking={session.tracking}
          progress={session.progress}
          submitMatches={session.submitMatches}
          active
          splitView
          activeDetailKey={session.detail?.summary.flight_key ?? null}
          onOpenDetail={session.openFlightDetail}
        />
      );
    }
    if (view === 'routes') return <RouteLibraryPanel active splitView />;
    return <ObservationView detail={session.detail} splitView />;
  };

  const showFlightBanner = state.flight_mode && (Boolean(wb.error) || (Boolean(wb.status) && wb.status !== '航班工作台'));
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
          splitValidation={splitValidation}
          onSplitValidation={() => setSplitValidation(value => !value)}
          angleMeasureActive={angleMeasureActive}
          angleEdges={angleEdges}
          onToggleAngleMeasure={() => {
            setAngleMeasureActive(active => {
              const next = !active;
              if (!next) setAngleEdges([]);
              else wb.dispatch({ type: 'status', value: '转角测量 · 请在地图上依次点击两条相连的边' });
              return next;
            });
          }}
          onClearAngleEdges={() => setAngleEdges([])}
          onHighlightClusterEdges={setInspectedClusterEdges}
        />
      ) : (
        flightLeft && (
          <MapSelectionRail
            state={state}
            layers={layers}
            onLayers={setLayers}
            splitView={splitView}
            onOpenDetail={session.openFlightDetail}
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
              <FlightPanel
                tracking={session.tracking}
                progress={session.progress}
                submitMatches={session.submitMatches}
                active={false}
                splitView
                activeDetailKey={session.detail?.summary.flight_key ?? null}
                onOpenDetail={session.openFlightDetail}
              />
            )}
            {!splitViews.includes('routes') && <RouteLibraryPanel active={false} splitView />}
          </>
        ) : (
          <>
            {renderMapView('flight', wb.view === 'map')}
            {dualMap && renderMapView('route', wb.view === 'route-map')}
            {state.flight_mode && (
              <FlightPanel
                tracking={session.tracking}
                progress={session.progress}
                submitMatches={session.submitMatches}
                active={wb.view === 'flights'}
                splitView={false}
                activeDetailKey={session.detail?.summary.flight_key ?? null}
                onOpenDetail={session.openFlightDetail}
              />
            )}
            {state.flight_mode && <RouteLibraryPanel active={wb.view === 'routes'} splitView={false} />}
            {state.flight_mode && wb.view === 'observations' && <ObservationView detail={session.detail} splitView={false} />}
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

        {showFlightBanner && (
          <Alert
            variant={wb.error ? 'destructive' : 'default'}
            className="flight-status-toast absolute left-1/2 top-3 z-[1350] w-auto max-w-[min(420px,calc(100%-28px))] -translate-x-1/2 bg-background/95 py-1.5 shadow-md backdrop-blur-xs"
            role={wb.error ? 'alert' : 'status'}
          >
            <span>{wb.error || wb.status}</span>
            <Button
              variant="ghost"
              size="icon-xs"
              className="h-5 w-5 text-current opacity-70 hover:opacity-100"
              aria-label="关闭提示"
              onClick={() => wb.dispatch({ type: 'status', value: '航班工作台' })}
            >
              <X className="h-3.5 w-3.5" />
            </Button>
          </Alert>
        )}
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
        currentView={wb.view}
        hasDetail={Boolean(session.detail)}
        error={wb.error}
        status={wb.status}
        tabTitle={tabTitle}
        onDragOver={event => { if (draggedView) event.preventDefault(); }}
        onDrop={layout.returnToSingleView}
        onDragStart={layout.startDrag}
        onDragEnd={layout.finishDrag}
        onSelectView={view => wb.dispatch({ type: 'view', value: view })}
        onClearError={() => wb.dispatch({ type: 'clear-error' })}
      />

      {algorithmDemoOpen && <AlgorithmDemoView onClose={() => setAlgorithmDemoOpen(false)} />}

      {wb.busy && (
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
        <WorkbenchProvider>
          <Workspace />
        </WorkbenchProvider>
      </TooltipProvider>
    </ErrorBoundary>
  );
}
