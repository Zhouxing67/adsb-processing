import { useMemo } from 'react';
import type { WorkbenchState } from '@/api/types';
import type { LayerSettings } from '@/features/surface/Inspector';
import { SearchPanel } from '@/features/surface/SearchPanel';
import { MapToolbar } from '@/features/layout/MapToolbar';
import { findFlightsByEndpointBounds } from '@/features/flights/standBoxSelect';
import { useFlightMapProjection } from '@/features/flights/FlightWorkspace';
import { useObservationLayers } from '@/features/map/useObservationLayers';
import { selectObservation } from '@/state/map/useObservationStore';
import { isParkingEdgeFeature } from '@/domain/features';
import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { mapActions } from '@/state/map/mapActions';
import { showStatus } from '@/state/notifications/useStatusStore';
import type { useTopologySession } from './useTopologySession';
import type { MapPreviewLine } from '@/features/map/types';
import { MapWorkspacePane } from './MapWorkspacePane';
import { useWorkspaceMapProjection } from './useWorkspaceMapProjection';

interface FlightMapPaneProps {
  active: boolean;
  state: WorkbenchState;
  layers: LayerSettings;
  zoomLocked: boolean;
  topology: ReturnType<typeof useTopologySession>;
  highlightOverlays: MapPreviewLine[];
  onToggleZoomLocked(): void;
  onToggleSpreadRoutes(): void;
  onOpenLeftRail(): void;
}
export function FlightMapPane({ active, state, layers, zoomLocked, topology, highlightOverlays,
  onToggleZoomLocked, onToggleSpreadRoutes, onOpenLeftRail }: FlightMapPaneProps) {
  const selectedFeature = useSurfaceBrowseStore(store => store.selected);
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const focusFeatureRequest = useSurfaceBrowseStore(store => store.focusFeatureRequest);
  const standAssignActive = useStandAssignStore(store => store.active);
  const boxSelectActive = useStandAssignStore(store => store.boxSelectActive);
  const projection = useWorkspaceMapProjection();
  const inspection = useFlightMapProjection();
  const observation = useObservationLayers(projection.flights);
  const selectedComparisonKey = useRouteInspectionStore(store => store.selectedComparisonKey);
  const railHoveredTarget = useMapLayerStore(store => store.hoveredTarget);
  const selected = useMemo(() => [...(selectedFeature ? [selectedFeature] : []), ...topology.angleEdges], [selectedFeature, topology.angleEdges]);
  return <MapWorkspacePane active={active} layers={layers} view={{
    ...projection, state, baseLayer: layers.base, mapId: 'map', selected, focusFeatureRequest,
    showTaxiways: layers.taxiways, showRunways: layers.runways,
    showRunwayInterfaces: layers.runwayInterfaces || topologyOpen,
    showParking: layers.parking,
    showStandLabels: layers.parking && layers.standLabels,
    showIntermediateNodes: layers.intermediateNodes || topologyOpen,
    spreadRoutes: layers.spreadRoutes, colorByCluster: layers.colorByCluster,
    zoomLocked, highlightOverlays, suppressIncidentHighlight: Boolean(topology.mapHighlight.suppressIncident),
    observation, railHoveredTarget, selectedComparisonKey, onObservationClick: id => selectObservation(id, true),
    boxSelectEnabled: standAssignActive && boxSelectActive, boxSelectSticky: true,
    onFeature: feature => {
      if (topology.pickAngleEdge(feature)) return;
      if (standAssignActive && isParkingEdgeFeature(feature) && feature.properties.ref) {
        standAssignActions.setTargetStand(feature.properties.ref); showStatus(`目标机位：${feature.properties.ref}`); return;
      }
      surfaceBrowseActions.selectFeature({ value: feature });
    },
    onBoxSelect: bounds => {
      const keys = findFlightsByEndpointBounds(projection.flights, bounds);
      standAssignActions.setBoxSelectActive(false);
      if (!keys.length) { showStatus('框选范围内无航班端点'); return; }
      standAssignActions.setScopedKeys(keys);
      if (!inspection) mapActions.isolateFlight({ key: keys[0] });
      onOpenLeftRail(); showStatus(`已框选 ${keys.length} 条航班`);
    },
    onComparisonFlightClick: key => {
      routeInspectionActions.selectComparisonFlight(key);
      const id = useRouteInspectionStore.getState().comparisonRouteId;
      if (id) routeInspectionActions.inspectFlights(id);
    },
    onFlightClick: key => { onOpenLeftRail(); useFlightInspectionStore.getState().select(key); mapActions.highlightFlight({ key }); },
    onRouteClick: routeId => { onOpenLeftRail(); useRouteTableInspectionStore.getState().select(routeId); mapActions.highlightRoute({ routeId }); },
  }} toolbar={(exporting, onExportImage) => <MapToolbar zoomLocked={zoomLocked} onToggleZoomLocked={onToggleZoomLocked}
    spreadRoutes={layers.spreadRoutes} onToggleSpreadRoutes={onToggleSpreadRoutes} exporting={exporting} onExportImage={onExportImage} />}>
    <SearchPanel avoidToolDock={false} />
  </MapWorkspacePane>;
}
