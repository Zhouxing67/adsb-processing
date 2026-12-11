import type { SelectedFeature } from '@/api/types';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import type { EditorTool, FocusFeatureRequest } from '@/state/workbench/types';
import { create } from 'zustand';

interface EditorState {
  tool: EditorTool;
  selected: SelectedFeature | null;
  focusFeatureRequest: FocusFeatureRequest | null;
  graphConflictVersion: number;
  hasUnsavedChanges: boolean;
  topologyOpen: boolean;
  searchOpen: boolean;
  detailsOpen: boolean;
}
export const useEditorStore = create<EditorState>(() => ({
  tool: 'inspect', selected: null, focusFeatureRequest: null,
  graphConflictVersion: 0, hasUnsavedChanges: false,
  topologyOpen: false, searchOpen: false, detailsOpen: false,
}));

export const editorActions = {
  setTool(value: EditorTool) {
    useStatusStore.getState().clearError();
    useEditorStore.setState({ tool: value, selected: null });
  },
  selectFeature({ value, focus }: { value: SelectedFeature | null; focus?: boolean }) {
    useStatusStore.getState().clearError();
    useEditorStore.setState(state => ({
      selected: value, detailsOpen: Boolean(value),
      focusFeatureRequest: value && focus
        ? { feature: value, seq: (state.focusFeatureRequest?.seq ?? 0) + 1 }
        : state.focusFeatureRequest,
    }));
  },
  focusFeature(value: FocusFeatureRequest['feature']) {
    useEditorStore.setState(state => ({
      focusFeatureRequest: { feature: value, seq: (state.focusFeatureRequest?.seq ?? 0) + 1 },
    }));
  },
  setPanel({ panel, value }: { panel: 'topologyOpen' | 'searchOpen' | 'detailsOpen'; value: boolean }) {
    useEditorStore.setState({ [panel]: value });
  },
  markUnsaved(value: boolean) { useEditorStore.setState({ hasUnsavedChanges: value }); },
  cancelConflict() {
    useEditorStore.setState(state => ({ selected: null, graphConflictVersion: state.graphConflictVersion + 1 }));
  },
};
