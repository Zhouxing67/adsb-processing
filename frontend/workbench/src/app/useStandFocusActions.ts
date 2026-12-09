import type { EdgeProperties, GeoFeature, LineGeometry, SelectedFeature, StandCluster, WorkbenchState } from '@/api/types';
import { formatClusterLabel, isNodeFeature, isParkingEdgeFeature, isSameEdge, matchClusterEdges } from '@/domain/features';
import { MAP_OVERLAY_COLORS } from '@/domain/palette';
import { EMPTY_MAP_HIGHLIGHT } from '@/features/map/types';
import type { MapHighlightState, MapPreviewLine } from '@/features/map/types';
import { editorActions } from '@/state/editor/useEditorStore';
import { showStatus } from '@/state/notifications/useStatusStore';
import { routeInspectionActions } from '@/state/routes/useRouteInspectionStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { useMemo } from 'react';

type EdgeFeature = GeoFeature<LineGeometry, EdgeProperties>;

interface UseStandFocusActionsOptions {
  state: WorkbenchState | null;
  splitView: boolean;
  selectedFeature: SelectedFeature | null;
  reviewedClusterId: number | null;
  setReviewedClusterId(id: number | null): void;
  setMapHighlight(next: MapHighlightState): void;
  setRightOpen(open: boolean): void;
}

export function useStandFocusActions({
  state,
  splitView,
  selectedFeature,
  reviewedClusterId,
  setReviewedClusterId,
  setMapHighlight,
  setRightOpen,
}: UseStandFocusActionsOptions) {
  const reviewedCluster: StandCluster | null = useMemo(
    () =>
      reviewedClusterId === null
        ? null
        : (state?.stand_clusters ?? []).find(cluster => cluster.c_id === reviewedClusterId) ?? null,
    [reviewedClusterId, state?.stand_clusters],
  );

  const reviewedClusterEdges: EdgeFeature[] = useMemo(() => {
    if (!reviewedCluster || !state) return [];
    return matchClusterEdges(state.edges.features, reviewedCluster);
  }, [reviewedCluster, state]);

  const clusterHighlightOverlays: MapPreviewLine[] = useMemo(() => {
    if (!reviewedCluster || reviewedClusterEdges.length === 0) return [];
    const selectedEdge = selectedFeature && !isNodeFeature(selectedFeature) ? selectedFeature : null;
    const overlays: MapPreviewLine[] = reviewedClusterEdges.map(edge => ({
      geometry: edge.geometry,
      color: MAP_OVERLAY_COLORS.clusterContext,
      emphasis: false,
    }));
    if (selectedEdge && reviewedClusterEdges.some(edge => isSameEdge(edge.properties, selectedEdge.properties))) {
      overlays.push({
        geometry: selectedEdge.geometry,
        color: MAP_OVERLAY_COLORS.clusterFocusEdge,
        emphasis: true,
      });
    }
    return overlays;
  }, [reviewedCluster, reviewedClusterEdges, selectedFeature]);

  const focusEdgesOnMap = (matchedEdges: EdgeFeature[], statusText: string) => {
    setMapHighlight({
      overlays: matchedEdges.map(edge => ({
        geometry: edge.geometry,
        color: MAP_OVERLAY_COLORS.clusterContext,
        emphasis: false,
      })),
    });
    if (matchedEdges.length > 0) {
      editorActions.selectFeature({ value: matchedEdges[0], focus: true });
      if (!splitView) navigateTo('map');
    }
    showStatus(statusText);
  };

  const handleFocusStand = (standRef: string) => {
    if (!state) return;
    const matched = state.edges.features.filter(
      edge => isParkingEdgeFeature(edge) && edge.properties.ref === standRef,
    );
    focusEdgesOnMap(
      matched,
      matched.length ? `已在地图定位机位 ${standRef}` : `图上未找到机位 ${standRef} 对应的边`,
    );
  };

  const handleFocusCluster = (clusterId: number) => {
    if (!state) return;
    const cluster = (state.stand_clusters ?? []).find(item => item.c_id === clusterId);
    if (!cluster) return;
    const matched = matchClusterEdges(state.edges.features, cluster);
    setMapHighlight({
      overlays: matched.map(edge => ({
        geometry: edge.geometry,
        color: MAP_OVERLAY_COLORS.clusterContext,
        emphasis: false,
      })),
    });
    if (matched.length > 0) {
      editorActions.focusFeature(matched[0]);
      if (!splitView) navigateTo('map');
    }
    showStatus(
      matched.length
        ? `已在地图高亮机位组 ${formatClusterLabel(cluster)}（${matched.length} 条机位边）`
        : `机位组 ${formatClusterLabel(cluster)} 在当前图上没有匹配的机位边`,
    );
  };

  const handleInspectCluster = (clusterId: number) => {
    if (!state) return;
    const cluster = (state.stand_clusters ?? []).find(item => item.c_id === clusterId);
    if (!cluster) return;
    const matched = matchClusterEdges(state.edges.features, cluster);
    routeInspectionActions.inspectFlights(null);
    routeInspectionActions.setPanel({ panel: 'coverageOpen', value: false });
    routeInspectionActions.setPanel({ panel: 'anomaliesOpen', value: false });
    setReviewedClusterId(clusterId);
    setMapHighlight(EMPTY_MAP_HIGHLIGHT);
    editorActions.selectFeature({ value: null });
    setRightOpen(true);
    if (matched.length > 0) {
      editorActions.focusFeature(matched[0]);
      if (state.flight_mode && !splitView) navigateTo('map');
    }
    showStatus(
      matched.length
        ? `机位组 ${formatClusterLabel(cluster)}（${matched.length} 条机位边）`
        : `机位组 ${formatClusterLabel(cluster)} 在当前图上没有匹配的机位边`,
    );
  };

  const handleReviewCluster = (clusterId: number | null) => {
    if (clusterId === null || !state) {
      setReviewedClusterId(null);
      setMapHighlight(EMPTY_MAP_HIGHLIGHT);
      editorActions.selectFeature({ value: null });
      return;
    }
    const clusters = state.stand_clusters ?? [];
    const index = clusters.findIndex(item => item.c_id === clusterId);
    const cluster = index >= 0 ? clusters[index] : null;
    if (!cluster) return;
    const matched = matchClusterEdges(state.edges.features, cluster);
    setReviewedClusterId(clusterId);
    setMapHighlight(EMPTY_MAP_HIGHLIGHT);
    editorActions.selectFeature({ value: null });
    setRightOpen(true);
    if (matched.length > 0) {
      editorActions.focusFeature(matched[0]);
    }
    showStatus(`机位聚类检查 ${index + 1} / ${clusters.length}，当前为 ${formatClusterLabel(cluster)}（${matched.length} 条机位边）`);
  };

  return {
    reviewedCluster,
    reviewedClusterEdges,
    clusterHighlightOverlays,
    handleFocusStand,
    handleFocusCluster,
    handleInspectCluster,
    handleReviewCluster,
  };
}
