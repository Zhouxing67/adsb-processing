import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { useTopologySession } from './useTopologySession';
import { useStandFocusActions } from './useStandFocusActions';

export function useSurfaceWorkspace(extraContext = false) {
  const state = useWorkbenchState();
  const selectedFeature = useSurfaceBrowseStore(store => store.selected);
  const detailsOpen = useSurfaceBrowseStore(store => store.detailsOpen);
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const topology = useTopologySession(topologyOpen);
  const hasRightContext = Boolean(extraContext || (selectedFeature && detailsOpen) || topology.reviewedClusterId !== null);
  return { state, selectedFeature, detailsOpen, topologyOpen, topology, hasRightContext };
}

export function useSurfaceFocus(surface: ReturnType<typeof useSurfaceWorkspace>, onShowMap: (() => void) | undefined,
  setRightOpen: (open: boolean) => void, onInspectCluster?: () => void) {
  const { state, selectedFeature, topology } = surface;
  const focus = useStandFocusActions({ state, onShowMap, selectedFeature,
    reviewedClusterId: topology.reviewedClusterId, setReviewedClusterId: topology.setReviewedClusterId,
    setMapHighlight: topology.setMapHighlight, setRightOpen, onInspectCluster });
  const highlightOverlays = focus.focusOverlays.length ? focus.focusOverlays
    : focus.reviewedCluster ? focus.clusterHighlightOverlays : topology.mapHighlight.overlays;
  return { focus, highlightOverlays };
}
