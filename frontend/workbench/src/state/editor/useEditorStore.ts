import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import type { EditorTool } from '@/state/workbench/types';
import { create } from 'zustand';

interface EditorState {
  tool: EditorTool;
  graphConflictVersion: number;
  hasUnsavedChanges: boolean;
}
export const useEditorStore = create<EditorState>(() => ({
  tool: 'inspect', graphConflictVersion: 0, hasUnsavedChanges: false,
}));
export const editorActions = {
  setTool(value: EditorTool) {
    useStatusStore.getState().clearError();
    useEditorStore.setState({ tool: value });
    useSurfaceBrowseStore.setState({ selected: null });
  },
  markUnsaved(value: boolean) { useEditorStore.setState({ hasUnsavedChanges: value }); },
  cancelConflict() {
    surfaceBrowseActions.selectFeature({ value: null });
    useEditorStore.setState(state => ({ graphConflictVersion: state.graphConflictVersion + 1 }));
  },
};
