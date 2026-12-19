import type { EdgeProperties, GeoFeature, LineGeometry, SelectedFeature } from '@/api/types';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import type { FocusFeatureRequest } from '@/state/workbench/types';
import { create } from 'zustand';

interface SurfaceBrowseState {
  selected: SelectedFeature | null;
  focusedEdges: GeoFeature<LineGeometry, EdgeProperties>[];
  focusFeatureRequest: FocusFeatureRequest | null;
  topologyOpen: boolean;
  searchOpen: boolean;
  detailsOpen: boolean;
}
export const useSurfaceBrowseStore = create<SurfaceBrowseState>(() => ({
  selected: null, focusedEdges: [], focusFeatureRequest: null, topologyOpen: false, searchOpen: false, detailsOpen: false,
}));
export const surfaceBrowseActions = {
  selectFeature({ value, focus }: { value: SelectedFeature | null; focus?: boolean }) {
    useStatusStore.getState().clearError();
    useSurfaceBrowseStore.setState(state => ({
      selected: value, focusedEdges: [], detailsOpen: Boolean(value),
      focusFeatureRequest: value && focus
        ? { feature: value, seq: (state.focusFeatureRequest?.seq ?? 0) + 1 }
        : state.focusFeatureRequest,
    }));
  },
  focusFeature(value: FocusFeatureRequest['feature'], focusedEdges: SurfaceBrowseState['focusedEdges'] = []) {
    useSurfaceBrowseStore.setState(state => ({
      focusedEdges,
      focusFeatureRequest: { feature: value, seq: (state.focusFeatureRequest?.seq ?? 0) + 1 },
    }));
  },
  setPanel({ panel, value }: { panel: 'topologyOpen' | 'searchOpen' | 'detailsOpen'; value: boolean }) {
    useSurfaceBrowseStore.setState({ [panel]: value });
  },
};
