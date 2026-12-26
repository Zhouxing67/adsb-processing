import { useStemMode } from '@/state/routes/useStemMode';
import { TableSubview } from '@/features/shared/TableSubview';
import { useFlightWorkspaceLayout } from './useWorkspaceLayout';
import { selectObservation, useObservationStore } from '@/state/map/useObservationStore';
import { useEffect, useLayoutEffect, useMemo, useState } from 'react';
import { FlightHotkeys } from './FlightHotkeys';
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
import { useSurfaceInspector } from './SurfaceInspector';

export function FlightWorkspace() {
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
  const stemSupport = useStemMode(state => state.active && state.detail?.view === 'flights' ? state.detail.id : null);
  const session = useFlightSession(stemSupport ?? inspectedRouteId);
  const surface = useSurfaceWorkspace();
  const { state, topology } = surface;
  const currentView = useNavigationStore(store => store.view);
  const layout = useFlightWorkspaceLayout({ topologyOpen: surface.topologyOpen,
    currentView, onSelectView: navigateTo });
  const { focus, highlightOverlays: baseHighlightOverlays } = useSurfaceFocus(surface, () => { if (!layout.splitViews?.includes('map')) navigateTo('map'); });
  const inspector = useSurfaceInspector(focus);
  const { splitViews, splitView } = layout;
  const flightsVisible = splitViews ? splitViews.includes('flights') : currentView === 'flights';
  const routesVisible = splitViews ? splitViews.includes('routes') : currentView === 'routes';
  const supportKey = routesVisible ? session.supportObservation : null;
  const flightKey = flightsVisible ? session.detailKey : null;
  useLayoutEffect(() => {
    useObservationStore.setState({ supportKey });
    return () => { useObservationStore.setState({ supportKey: null }); };
  }, [supportKey]);
  const shortcutContext = currentView === 'routes' && (inspectedRouteId || stemSupport)
    ? supportKey ? 'observations' : 'route-flights'
    : currentView === 'flights' && flightKey ? 'observations' : currentView;
  const [mapAnchor, setMapAnchor] = useState<HTMLDivElement | null>(null);
  const observationsVisible = Boolean(supportKey || flightKey);
  useEffect(() => {
    if (!observationsVisible && useObservationStore.getState().raw) {
      useObservationStore.setState({ selectedId: null, focusRequest: null });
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
    layout.restoreMapLayout();
  };
  if (!state) return <LoadingFallback />;
  const renderMap = (active: boolean) => <FlightMapPane active={active} observationAnchor={setMapAnchor} state={state} layers={layout.layers}
    zoomLocked={layout.zoomLocked} topology={topology} highlightOverlays={highlightOverlays}
    onToggleZoomLocked={() => layout.setZoomLocked(value => !value)}
    onToggleSpreadRoutes={() => layout.setLayers(value => ({ ...value, spreadRoutes: !value.spreadRoutes }))}
    onOpenLeftRail={() => layout.setLeftOpen(true)}
    onSelectObservation={id => {
      selectObservation(id, 'map');
      if (!supportKey) {
        session.openObservationDetail();
        layout.revealFlightFromMap();
      }
    }} />;
  const renderFlights = (active: boolean) => {
    const observation = flightKey && <ObservationView mapAnchor={mapAnchor} key={flightKey} flightKey={flightKey}
      backLabel="航班列表" onClose={closeObservations} />;
    return <TableSubview active={active} detail={observation}>
      <FlightPanel progress={session.progress} active={active && !flightKey} />
    </TableSubview>;
  };
  const routes = <WorkspaceRouteLibraryPanel onOpenDetail={session.openSupportObservation}
    observation={supportKey && <ObservationView mapAnchor={mapAnchor} key={supportKey} flightKey={supportKey}
      backLabel="支撑航班" onClose={session.closeFlightDetail} />} />;
  const renderPane = (view: MainView) => {
    if (view === 'map') return renderMap(true);
    if (view === 'flights') return renderFlights(true);
    return routes;
  };
  return <RouteWorkspaceProvider active={inspectingRoutes || routesVisible}
    splitView={splitView} openLayout={layout.openRouteInspection} revealRoutes={layout.revealRoutes}>
    <FlightWorkspaceProvider runwayOptions={runwayOptions} active={inspectingFlights || flightsVisible}
      splitView={splitView} onOpenDetail={session.openFlightDetail} tracking={session.tracking} submitMatches={session.submitMatches} openLayout={layout.openFlightInspection}>
      <FlightHotkeys view={shortcutContext} flightCatalogue={inspectingFlights && !flightKey} routeCatalogue={inspectingRoutes && !inspectedRouteId} />
      <WorkspaceShell layout={layout} trafficRail={layout.flightLeft}
        splitterResizing={layout.splitterResizing} dropSide={layout.dropSide}
        mainInteractions={{ onDragOver: layout.handleWorkspaceDragOver, onDragLeave: layout.handleWorkspaceDragLeave, onDrop: layout.dropIntoWorkspace }}
        left={layout.topologyLeft ? <TopologyPanel angleMeasureActive={topology.angleMeasureActive} angleEdges={topology.angleEdges}
          reviewedClusterId={topology.reviewedClusterId} onToggleAngleMeasure={topology.toggleAngleMeasure}
          onClearAngleEdges={topology.clearAngleEdges} onSetMapHighlight={topology.setMapHighlight} onReviewCluster={focus.handleReviewCluster} />
          : layout.flightLeft && <MapSelectionRail state={state} layers={layout.layers} onLayers={layout.setLayers} splitView={splitView}
            activeClusterId={topology.reviewedClusterId} onOpenDetail={session.openFlightDetail} onFocusCluster={focus.handleInspectCluster} />}
        right={inspector}
        footer={<WorkspaceFooter shellLeft={layout.leftOpen} splitView={splitView} draggedView={layout.draggedView}
          splitViews={splitViews} currentView={currentView}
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
        </>}
        <FlightStatusBanner />
      </WorkspaceShell>
      <RouteCoverageDialog onFocusStand={focus.handleFocusStand} onFocusCluster={focus.handleFocusCluster} />
    </FlightWorkspaceProvider>
  </RouteWorkspaceProvider>;
}
