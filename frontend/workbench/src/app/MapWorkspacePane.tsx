import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useMapCategoryProjection } from '@/features/map/useMapCategoryProjection';
import { useRouteMapProjection } from '@/features/routes/RouteWorkspace';
import type { RouteTableInspection } from '@/features/routes/useRouteTableInspection';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { useFlightMapProjection } from '@/features/flights/FlightWorkspace';
import type { MapFlightEntry, SelectedFeature, SourceEdgeFeatureCollection, WorkbenchState } from '@/api/types';
import { isParkingEdgeFeature } from '@/domain/features';
import type { GeoBounds } from '@/domain/geometry';
import { lineIntersectsBounds } from '@/domain/geometry';
import { findFlightsByEndpointBounds } from '@/features/flights/standBoxSelect';
import { EditorToolOverlay } from '@/features/graph-editor/EditorToolOverlay';
import type { LayerSettings } from '@/features/graph-editor/Inspector';
import { SearchPanel } from '@/features/graph-editor/SearchPanel';
import { SourceOverlapPicker } from '@/features/graph-editor/SourceOverlapPicker';
import { ToolDock } from '@/features/graph-editor/ToolDock';
import type { AngleMeasureEdge } from '@/features/graph-editor/TopologyPanel';
import type { useDeriveSourceController } from '@/features/graph-editor/useDeriveSourceController';
import type { useGraphEditorMachine } from '@/features/graph-editor/useGraphEditorMachine';
import { MapToolbar } from '@/features/layout/MapToolbar';
import { Spinner } from '@/components/ui/spinner';
import type { MapExportFormat } from '@/features/map/mapExport';
import type { MapPreviewLine } from '@/features/map/types';
import { cn } from '@/lib/utils';
import { useEditorStore } from '@/state/editor/useEditorStore';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { mapActions } from '@/state/map/mapActions';
import { resolveMapFlights, useWorkspaceMapLayers, useMapLayerStore } from '@/state/map/useMapLayerStore';
import { useObservationStore } from '@/state/map/useObservationStore';
import { showStatus } from '@/state/notifications/useStatusStore';
import type { RouteComparisonTrajectory } from '@/api/types';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import { useQueryClient } from '@tanstack/react-query';
import type { FocusRequest } from '@/state/map/mapLayerCollection';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { lazy, memo, Suspense, useMemo, useState } from 'react';

const MapView = lazy(async () => ({ default: (await import('@/features/map/MapView')).MapView }));

const EMPTY_COMPARISONS: Map<string, RouteComparisonTrajectory> = new Map();

interface MapWorkspacePaneProps {
  active: boolean;
  state: WorkbenchState;
  layers: LayerSettings;
  showSourceEdges: boolean;
  sourceEdges: SourceEdgeFeatureCollection | null;
  graphEditing: boolean;
  zoomLocked: boolean;
  angleEdges: AngleMeasureEdge[];
  highlightOverlays: MapPreviewLine[];
  suppressIncidentHighlight: boolean;
  editor: ReturnType<typeof useGraphEditorMachine>;
  derive: ReturnType<typeof useDeriveSourceController>;
  onToggleEditing(): void;
  onToggleZoomLocked(): void;
  onToggleSpreadRoutes(): void;
  onPickAngleEdge(feature: SelectedFeature): boolean;
  onOpenLeftRail(): void;
}

export const MapWorkspacePane = memo(function MapWorkspacePane(props: MapWorkspacePaneProps) {
  const inspectionProjection = useFlightMapProjection();
  const routeProjection = useRouteMapProjection();
  return <MapWorkspaceContent {...props} inspectionProjection={inspectionProjection} routeProjection={routeProjection} />;
});

const MapWorkspaceContent = memo(function MapWorkspaceContent({
  inspectionProjection, routeProjection,
  active,
  state,
  layers,
  showSourceEdges,
  sourceEdges,
  graphEditing,
  zoomLocked,
  angleEdges,
  highlightOverlays,
  suppressIncidentHighlight,
  editor,
  derive,
  onToggleEditing,
  onToggleZoomLocked,
  onToggleSpreadRoutes,
  onPickAngleEdge,
  onOpenLeftRail,
}: MapWorkspacePaneProps & { routeProjection?: RouteTableInspection['projection']; inspectionProjection?: { visibleFlights: Map<string, MapFlightEntry>; focusRequest: FocusRequest | null } }) {
  const selectedFeature = useEditorStore(store => store.selected);
  const topologyOpen = useEditorStore(store => store.topologyOpen);
  const editorTool = useEditorStore(store => store.tool);
  const focusFeatureRequest = useEditorStore(store => store.focusFeatureRequest);
  const observationLocation = useObservationStore(store => store.location);
  const routesVisible = useMapLayerStore(store => store.routesLayer.visible);
  const standAssignActive = useStandAssignStore(store => store.active);
  const standBoxSelectActive = useStandAssignStore(store => store.boxSelectActive);
  const { trajectories: comparisonTrajectories } = useRouteComparison();

  const {
    visibleMapFlights: manualFlights,
    visibleMapRoutes: manualRoutes,
    flightFocusRequest: manualFocus,
    flightFitVersion,
    routeFocusRequest: manualRouteFocus,
    routeFitVersion,
  } = useWorkspaceMapLayers();

  const { flights: visibleMapFlights, routes: visibleMapRoutes, comparisons: visibleComparisonTrajectories } = useMapCategoryProjection(
    inspectionProjection?.visibleFlights ?? manualFlights,
    routeProjection?.visibleRoutes ?? manualRoutes,
    (routeProjection || routesVisible) ? comparisonTrajectories : EMPTY_COMPARISONS,
  );
  const routeFocusRequest = routeProjection ? routeProjection.focusRequest : manualRouteFocus;
  const flightFocusRequest = inspectionProjection ? inspectionProjection.focusRequest : manualFocus;
  const selectedFeatures = useMemo(() => {
    const base = selectedFeature ? [...editor.selection, selectedFeature] : [...editor.selection];
    return angleEdges.length ? [...base, ...angleEdges] : base;
  }, [editor.selection, selectedFeature, angleEdges]);

  const queryClient = useQueryClient();
  const handleMapFeature = (feature: SelectedFeature, clickPoint?: [number, number]) => {
    derive.clearInspectedSource();
    if (onPickAngleEdge(feature)) return;
    if (state.flight_mode && standAssignActive && isParkingEdgeFeature(feature) && feature.properties.ref) {
      standAssignActions.setTargetStand(feature.properties.ref);
      showStatus(`目标机位：${feature.properties.ref}`);
      return;
    }
    void editor.handleFeature(feature, clickPoint);
  };

  const handleBoxSelect = (bounds: GeoBounds) => {
    if (state.flight_mode && standAssignActive && standBoxSelectActive) {
      const matchedKeys = findFlightsByEndpointBounds(
        inspectionProjection?.visibleFlights ?? resolveMapFlights(queryClient, useMapLayerStore.getState().flightsLayer.entries),
        bounds,
      );
      standAssignActions.setBoxSelectActive(false);
      if (matchedKeys.length === 0) {
        showStatus('框选范围内无航班端点');
        return;
      }
      standAssignActions.setScopedKeys(matchedKeys);
      if (!inspectionProjection) mapActions.isolateFlight({ key: matchedKeys[0] });
      onOpenLeftRail();
      showStatus(`已框选 ${matchedKeys.length} 条航班`);
      return;
    }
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

  const [exporting, setExporting] = useState(false);
  const [mapOpened, setMapOpened] = useState(active);
  if (active && !mapOpened) setMapOpened(true);

  const effectiveShowTaxiways = layers.taxiways;
  const effectiveShowRunways = layers.runways;
  const effectiveShowRunwayInterfaces = layers.runwayInterfaces || topologyOpen || graphEditing;
  const effectiveShowParking = layers.parking || editorTool === 'cluster';
  const effectiveShowIntermediateNodes = layers.intermediateNodes || topologyOpen || graphEditing;
  const effectiveColorByCluster = layers.colorByCluster || editorTool === 'cluster';

  const handleExportImage = async (format: MapExportFormat) => {
    if (exporting) return;
    setExporting(true);
    try {
      const { exportAirportMap } = await import('@/features/map/mapExport');
      await exportAirportMap(
        {
          state,
          flights: visibleMapFlights,
          routes: visibleMapRoutes,
          comparisonTrajectories: visibleComparisonTrajectories,
          sourceEdges,
          visibility: {
            taxiways: effectiveShowTaxiways,
            runways: effectiveShowRunways,
            runwayInterfaces: effectiveShowRunwayInterfaces,
            parking: effectiveShowParking,
            intermediateNodes: effectiveShowIntermediateNodes,
            sourceEdges: showSourceEdges,
          },
          colorByCluster: effectiveColorByCluster,
          spreadRoutes: layers.spreadRoutes,
        },
        format,
      );
    } finally {
      setExporting(false);
    }
  };

  return (
    <section data-shortcut-context="map"
      className={cn(
        'main-view map-view absolute inset-0 h-full w-full',
        !active && 'hidden',
      )}
    >
      {(active || mapOpened) && <Suspense fallback={<div className="grid h-full place-items-center"><Spinner /></div>}>
        <MapView
          mapId="map"
          state={state}
          flights={visibleMapFlights}
          routes={visibleMapRoutes}
          comparisonTrajectories={visibleComparisonTrajectories}
          baseLayer={layers.base}
          showTaxiways={effectiveShowTaxiways}
          showRunways={effectiveShowRunways}
          showRunwayInterfaces={effectiveShowRunwayInterfaces}
          showSourceEdges={showSourceEdges}
          sourceEdges={sourceEdges}
          sourceEdgesInteractive={editorTool === 'derive' || editorTool === 'inspect'}
          selectedSourceEdgeId={derive.activeSourceId}
          showParking={effectiveShowParking}
          showStandLabels={effectiveShowParking && layers.standLabels}
          showIntermediateNodes={effectiveShowIntermediateNodes}
          spreadRoutes={layers.spreadRoutes}
          colorByCluster={effectiveColorByCluster}
          zoomLocked={zoomLocked}
          boxSelectEnabled={
            editorTool === 'cluster' ||
            editorTool === 'collapse' ||
            (state.flight_mode && standAssignActive && standBoxSelectActive)
          }
          boxSelectSticky={
            state.flight_mode && standAssignActive && standBoxSelectActive
              ? true
              : editorTool === 'cluster'
                ? editor.clusterBoxSelect
                : editor.collapseBoxSelect
          }
          selected={selectedFeatures}
          highlightOverlays={highlightOverlays}
          suppressIncidentHighlight={editor.dialog?.kind === 'collapse' || suppressIncidentHighlight}
          drawPoints={editor.drawPoints}
          previewOverlays={derive.preview ? derive.previewOverlays : editor.previewOverlays}
          focusFlightRequest={flightFocusRequest}
          focusRouteRequest={routeFocusRequest}
          focusFeatureRequest={focusFeatureRequest}
          fitMapVersion={flightFitVersion}
          fitRoutesVersion={routeFitVersion}
          observationLocation={observationLocation}
          onFeature={handleMapFeature}
          onSourceEdgeClick={derive.handleSourceEdgeClick}
          onMapClick={(lng, lat) => {
            if (!derive.handleMapClick(lng, lat)) void editor.handleMapClick(lng, lat);
          }}
          onBoxSelect={handleBoxSelect}
          onComparisonFlightClick={key => {
            routeInspectionActions.selectComparisonFlight(key);
            const routeId = useRouteInspectionStore.getState().comparisonRouteId;
            if (routeId) routeInspectionActions.inspectFlights(routeId);
          }}
          onFlightClick={key => {
            onOpenLeftRail();
            if (useFlightInspectionStore.getState().active) useFlightInspectionStore.getState().select(key);
            else mapActions.highlightFlight({ key });
          }}
          onRouteClick={routeId => {
            onOpenLeftRail();
            if (useRouteTableInspectionStore.getState().active) useRouteTableInspectionStore.getState().select(routeId);
            else mapActions.highlightRoute({ routeId });
          }}
        />
      </Suspense>}
      <MapToolbar
        editing={graphEditing}
        onEditing={onToggleEditing}
        zoomLocked={zoomLocked}
        onToggleZoomLocked={onToggleZoomLocked}
        spreadRoutes={layers.spreadRoutes}
        onToggleSpreadRoutes={onToggleSpreadRoutes}
        exporting={exporting}
        onExportImage={format => void handleExportImage(format)}
      />
      {!state.flight_mode && graphEditing && (
        <ToolDock onResetSelection={() => { editor.reset(); derive.cancel(); }} />
      )}
      <SearchPanel avoidToolDock={!state.flight_mode && graphEditing} />
      <SourceOverlapPicker
        candidates={derive.overlapCandidates}
        onSelect={derive.selectOverlapCandidate}
        onClose={derive.clearOverlaps}
      />
      <EditorToolOverlay
        collapseNodeIds={editor.collapseNodeIds}
        collapseBoxSelect={editor.collapseBoxSelect}
        clusterEdges={editor.clusterEdges}
        standClusters={state.stand_clusters ?? []}
        clusterBoxSelect={editor.clusterBoxSelect}
        selectionCount={editor.selection.length}
        drawPointCount={editor.drawPoints.length}
        drawAddNodeMode={editor.drawAddNodeMode}
        drawAeroway={editor.drawAeroway}
        drawRef={editor.drawRef}
        onDrawAddNodeModeChange={editor.setDrawAddNodeMode}
        onDrawAerowayChange={editor.setDrawAeroway}
        onDrawRefChange={editor.setDrawRef}
        onCollapseBoxSelectChange={editor.setCollapseBoxSelect}
        onPreviewCollapse={editor.previewCollapse}
        onClusterBoxSelectChange={editor.setClusterBoxSelect}
        onCreateCluster={editor.createCluster}
        onAssignCluster={editor.assignCluster}
        onUndoDrawPoint={editor.undoDrawPoint}
        onFinishStubConnection={editor.finishStubConnection}
        onReset={editor.reset}
      />
    </section>
  );
});
