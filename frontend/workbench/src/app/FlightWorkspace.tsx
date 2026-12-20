import { useFlightWorkspaceLayout } from './useWorkspaceLayout';
import { selectObservation, useObservationStore } from '@/state/map/useObservationStore';
import { useEffect, useLayoutEffect, useMemo } from 'react';
import { globalShortcutRegistry } from '@/components/ui/keyboard-shortcuts-core';
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from '@/components/ui/resizable';
import { FlightWorkspaceProvider, WorkspaceFlightPanel as FlightPanel, WorkspaceMapSelectionRail as MapSelectionRail } from '@/features/flights/FlightWorkspace';
import { RouteWorkspaceProvider, WorkspaceRouteLibraryPanel } from '@/features/routes/RouteWorkspace';
import { ObservationView } from '@/features/flights/ObservationView';
import { useFlightSession } from '@/features/flights/useFlightSession';
import { TopologyPanel } from '@/features/surface/TopologyPanel';
import { FlightStatusBanner, LoadingFallback, WorkspaceFooter } from '@/features/layout/WorkspaceFooter';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { navigateTo, useNavigationStore } from '@/state/workbench/useNavigationStore';
import type { MainView } from '@/state/workbench/types';
import { extractGraphRunwayOptions, isParkingEdgeFeature } from '@/domain/features';
import { MAP_OVERLAY_COLORS } from '@/domain/palette';
import type { MapPreviewLine } from '@/features/map/types';
import { useSurfaceWorkspace, useSurfaceFocus } from './useSurfaceWorkspace';
import { WorkspaceShell } from './WorkspaceShell';
import { FlightMapPane } from './FlightMapPane';
import { RouteCoverageDialog } from '@/features/routes/RouteCoveragePanel';
import { FlightRightRail } from './FlightRightRail';

export function FlightWorkspace() {
  const session = useFlightSession();
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
  const surface = useSurfaceWorkspace();
  const { state, topology } = surface;
  const currentView = useNavigationStore(store => store.view);
  const layout = useFlightWorkspaceLayout({ topologyOpen: surface.topologyOpen, hasRightContext: surface.hasRightContext,
    currentView, inspectedRouteId, onSelectView: navigateTo });
  const { focus, highlightOverlays: baseHighlightOverlays } = useSurfaceFocus(surface, () => { if (!layout.splitViews?.includes('map')) navigateTo('map'); }, layout.setRightOpen);
  useLayoutEffect(() => {
    useObservationStore.setState({ supportKey: layout.supportObservation });
    return () => { useObservationStore.setState({ supportKey: null }); };
  }, [layout.supportObservation]);
  const shortcutContext = currentView === 'routes' && inspectedRouteId
    ? layout.supportObservation ? 'support-observations' : 'route-flights' : currentView;
  useEffect(() => { globalShortcutRegistry.setContext(shortcutContext); }, [shortcutContext]);
  // Switching focus between split panes keeps the observation table visible.
  const observationsVisible = Boolean(layout.supportObservation) || (layout.splitViews
    ? layout.splitViews.includes('observations')
    : currentView === 'observations');
  useEffect(() => {
    if (!observationsVisible && useObservationStore.getState().raw) {
      useObservationStore.setState({ selectedId: null, focusSequence: 0 });
    }
  }, [observationsVisible]);
  const inspectingFlights = useFlightInspectionStore(store => store.active);
  const inspectingRoutes = useRouteTableInspectionStore(store => store.active);
  const previewStand = useStandAssignStore(store => store.previewStand);
  const targetStand = useStandAssignStore(store => store.active ? store.targetStand : null);
  const highlightOverlays = useMemo<MapPreviewLine[]>(() => {
    const stand = previewStand || targetStand;
    if (!stand || !state) return baseHighlightOverlays;
    return [...baseHighlightOverlays, ...state.edges.features
      .filter(edge => isParkingEdgeFeature(edge) && edge.properties.ref === stand)
      .map(edge => ({ geometry: edge.geometry, color: MAP_OVERLAY_COLORS.clusterFocusEdge, emphasis: true }))];
  }, [previewStand, targetStand, state, baseHighlightOverlays]);
  const runwayOptions = useMemo(() => state ? extractGraphRunwayOptions(state.edges.features) : [], [state]);
  const closeObservations = () => {
    session.closeFlightDetail();
    layout.closeObservation();
  };
  if (!state) return <LoadingFallback />;
  const { splitViews, splitView } = layout;
  const renderMap = (active: boolean) => <FlightMapPane active={active} state={state} layers={layout.layers}
    zoomLocked={layout.zoomLocked} topology={topology} highlightOverlays={highlightOverlays}
    onToggleZoomLocked={() => layout.setZoomLocked(value => !value)}
    onToggleSpreadRoutes={() => layout.setLayers(value => ({ ...value, spreadRoutes: !value.spreadRoutes }))}
    onOpenLeftRail={() => layout.setLeftOpen(true)}
    onSelectObservation={id => { selectObservation(id, true); if (!layout.supportObservation) { session.openObservationDetail(); layout.openObservation(); } }} />;
  const renderFlights = (active: boolean) => <FlightPanel progress={session.progress} active={active} />;
  const routes = <WorkspaceRouteLibraryPanel onOpenDetail={layout.openSupportObservation}
    observation={layout.supportObservation && <ObservationView key={layout.supportObservation}
      flightKey={layout.supportObservation} support onClose={layout.closeSupportObservation} />} />;
  const renderPane = (view: MainView) => {
    if (view === 'map') return renderMap(true);
    if (view === 'flights') return renderFlights(true);
    if (view === 'routes') return routes;
    return <ObservationView key={session.detailKey} flightKey={session.detailKey} onClose={closeObservations} />;
  };
  return <RouteWorkspaceProvider active={inspectingRoutes || (splitViews ? splitViews.includes('routes') : currentView === 'routes')}
    splitView={splitView} openLayout={layout.openRouteInspection} revealRoutes={layout.revealRoutes}>
    <FlightWorkspaceProvider runwayOptions={runwayOptions} active={inspectingFlights || (splitViews ? splitViews.includes('flights') : currentView === 'flights')}
      splitView={splitView} onOpenDetail={session.openFlightDetail} tracking={session.tracking} submitMatches={session.submitMatches} openLayout={layout.openFlightInspection}>
      <WorkspaceShell layout={layout} hasRightContext={surface.hasRightContext}
        splitterResizing={layout.splitterResizing} dropSide={layout.dropSide}
        mainInteractions={{ onDragOver: layout.handleWorkspaceDragOver, onDragLeave: layout.handleWorkspaceDragLeave, onDrop: layout.dropIntoWorkspace }}
        left={layout.topologyLeft ? <TopologyPanel angleMeasureActive={topology.angleMeasureActive} angleEdges={topology.angleEdges}
          reviewedClusterId={topology.reviewedClusterId} onToggleAngleMeasure={topology.toggleAngleMeasure}
          onClearAngleEdges={topology.clearAngleEdges} onSetMapHighlight={topology.setMapHighlight} onReviewCluster={focus.handleReviewCluster} />
          : layout.flightLeft && <MapSelectionRail state={state} layers={layout.layers} onLayers={layout.setLayers} splitView={splitView}
            activeClusterId={topology.reviewedClusterId} onOpenDetail={session.openFlightDetail} onFocusCluster={focus.handleInspectCluster} />}
        right={<FlightRightRail focus={focus} />}
        footer={<WorkspaceFooter shellLeft={layout.shellLeft} splitView={splitView} draggedView={layout.draggedView}
          splitViews={splitViews} currentView={currentView} hasDetail={Boolean(session.detailKey)}
          tabTitle={splitView ? '拖回标签栏退出分屏' : '拖至内容区分屏'}
          onDragOver={event => { if (layout.draggedView) event.preventDefault(); }} onDrop={layout.returnToSingleView}
          onDragStart={layout.startDrag} onDragEnd={layout.finishDrag} onSelectView={navigateTo} />}>
        {splitViews ? <>
          <ResizablePanelGroup orientation="horizontal" onLayoutChanged={layout.handleSplitLayoutChange} className="h-full w-full">
            <ResizablePanel id="left" defaultSize={`${layout.splitLeftSize}%`} minSize="25%" maxSize="75%" className="workspace-pane relative h-full">
              {renderPane(splitViews[0])}
            </ResizablePanel>
            <ResizableHandle withHandle data-testid="workspace-split-handle" onPointerDown={() => layout.setSplitterResizing(true)} />
            <ResizablePanel id="right" defaultSize={`${100 - layout.splitLeftSize}%`} minSize="25%" maxSize="75%" className="workspace-pane relative h-full">
              {renderPane(splitViews[1])}
            </ResizablePanel>
          </ResizablePanelGroup>
          {!splitViews.includes('flights') && renderFlights(false)}
        </> : <>
          {renderMap(currentView === 'map')}{renderFlights(currentView === 'flights')}
          {currentView === 'routes' && routes}
          {currentView === 'observations' && <ObservationView key={session.detailKey} flightKey={session.detailKey} onClose={closeObservations} />}
        </>}
        <FlightStatusBanner />
      </WorkspaceShell>
      <RouteCoverageDialog onFocusStand={focus.handleFocusStand} onFocusCluster={focus.handleFocusCluster} />
    </FlightWorkspaceProvider>
  </RouteWorkspaceProvider>;
}
