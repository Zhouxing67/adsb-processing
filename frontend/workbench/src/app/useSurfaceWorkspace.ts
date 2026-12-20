import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { useTopologySession } from './useTopologySession';
import { useStandFocusActions } from './useStandFocusActions';

export function useSurfaceWorkspace() {
  const state = useWorkbenchState();
  const selectedFeature = useSurfaceBrowseStore(store => store.selected);
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const topology = useTopologySession(topologyOpen);
  return { state, selectedFeature, topologyOpen, topology };
}

export function useSurfaceFocus(surface: ReturnType<typeof useSurfaceWorkspace>, onShowMap?: () => void) {
  const { state, selectedFeature, topology } = surface;
  const focus = useStandFocusActions({ state, onShowMap, selectedFeature,
    reviewedClusterId: topology.reviewedClusterId, setReviewedClusterId: topology.setReviewedClusterId,
    setMapHighlight: topology.setMapHighlight });
  const highlightOverlays = focus.focusOverlays.length ? focus.focusOverlays
    : focus.reviewedCluster ? focus.clusterHighlightOverlays : topology.mapHighlight.overlays;
  return { focus, highlightOverlays };
}
