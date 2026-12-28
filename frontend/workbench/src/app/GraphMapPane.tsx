import { MapWorkspacePane } from './MapWorkspacePane';
import { useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import type { MapFlightEntry, SelectedFeature, SourceEdgeFeatureCollection, WorkbenchState } from '@/api/types';
import type { GeoBounds } from '@/domain/geometry';
import { lineIntersectsBounds } from '@/domain/geometry';
import { EditorToolOverlay } from '@/features/graph-editor/EditorToolOverlay';
import type { LayerSettings } from '@/features/surface/Inspector';
import { SearchPanel } from '@/features/surface/SearchPanel';
import { SourceOverlapPicker } from '@/features/graph-editor/SourceOverlapPicker';
import { ToolDock } from '@/features/graph-editor/ToolDock';
import type { AngleMeasureEdge } from '@/features/surface/TopologyPanel';
import type { useDeriveSourceController } from '@/features/graph-editor/useDeriveSourceController';
import type { useGraphEditorMachine } from '@/features/graph-editor/useGraphEditorMachine';
import { MapToolbar } from '@/features/layout/MapToolbar';
import type { MapPreviewLine } from '@/features/map/types';
import { useEditorStore } from '@/state/editor/useEditorStore';
import { memo, useMemo } from 'react';

const EMPTY_FLIGHTS = new Map<string, MapFlightEntry>();


import type { RoutingEditor } from '@/features/graph-editor/RoutingPanel';

interface GraphMapPaneProps {
  routing: RoutingEditor;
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
  onPickAngleEdge(feature: SelectedFeature): boolean;
}

export const GraphMapPane = memo(function GraphMapPane({
  routing, active, state, layers, showSourceEdges, sourceEdges, graphEditing, zoomLocked,
  angleEdges, highlightOverlays, suppressIncidentHighlight, editor, derive,
  onToggleEditing, onToggleZoomLocked, onPickAngleEdge,
}: GraphMapPaneProps) {
  const selectedFeature = useSurfaceBrowseStore(store => store.selected);
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const editorTool = useEditorStore(store => store.tool);
  const focusFeatureRequest = useSurfaceBrowseStore(store => store.focusFeatureRequest);
  const selectedFeatures = useMemo(() => {
    const base = selectedFeature ? [...editor.selection, selectedFeature] : [...editor.selection];
    return angleEdges.length ? [...base, ...angleEdges] : base;
  }, [editor.selection, selectedFeature, angleEdges]);

  const handleMapFeature = (feature: SelectedFeature, clickPoint?: [number, number]) => {
    if (editorTool === 'routing') { routing.pick(feature); return; }
    derive.clearInspectedSource();
    if (onPickAngleEdge(feature)) return;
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

  return <MapWorkspacePane active={active} view={{
    routing: routing.overlay, mapId: 'map', state, flights: EMPTY_FLIGHTS, baseLayer: layers.base,
    showTaxiways: layers.taxiways || editorTool === 'routing', showRunways: layers.runways,
    showRunwayInterfaces: (layers.runways && layers.runwayInterfaces) || topologyOpen || graphEditing,
    showRunwayLabels: layers.runways && layers.runwayLabels,
    showSourceEdges, sourceEdges, sourceEdgesInteractive: editorTool === 'derive' || editorTool === 'inspect',
    selectedSourceEdgeId: derive.activeSourceId, showParking: layers.parking || editorTool === 'routing' || editorTool === 'cluster',
    showStandLabels: (layers.parking || editorTool === 'cluster') && layers.standLabels,
    showClusterLabels: (layers.parking || editorTool === 'cluster') && layers.clusterLabels,
    showIntermediateNodes: layers.intermediateNodes || topologyOpen || graphEditing,
    spreadRoutes: layers.spreadRoutes, colorByCluster: layers.colorByCluster || editorTool === 'cluster',
    zoomLocked, boxSelectEnabled: editorTool === 'cluster' || editorTool === 'collapse',
    boxSelectSticky: editorTool === 'cluster' ? editor.clusterBoxSelect : editor.collapseBoxSelect,
    selected: routing.overlay ? [] : selectedFeatures, highlightOverlays,
    suppressIncidentHighlight: editor.dialog?.kind === 'collapse' || suppressIncidentHighlight,
    drawPoints: editor.drawPoints, previewOverlays: derive.preview ? derive.previewOverlays : editor.previewOverlays,
    focusFeatureRequest, onFeature: handleMapFeature, onSourceEdgeClick: derive.handleSourceEdgeClick,
    onMapClick: (lng, lat) => { if (!derive.handleMapClick(lng, lat)) void editor.handleMapClick(lng, lat); },
    onBoxSelect: handleBoxSelect,
  }} toolbar={(exporting, onExportImage) => (
      <MapToolbar
        editing={graphEditing}
        onEditing={onToggleEditing}
        zoomLocked={zoomLocked}
        onToggleZoomLocked={onToggleZoomLocked}
        spreadRoutes={layers.spreadRoutes}
        exporting={exporting}
        onExportImage={onExportImage}
      />
    )}>
      {graphEditing && (
        <ToolDock onResetSelection={() => { editor.reset(); derive.cancel(); }} />
      )}
      <SearchPanel avoidToolDock={graphEditing} />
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
  </MapWorkspacePane>;
});
