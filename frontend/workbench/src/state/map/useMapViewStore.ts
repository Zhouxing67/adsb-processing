import { create } from 'zustand';
import type { MapCameraState } from '@/domain/mapCamera';

export type MapCategory = 'flights' | 'routes' | 'layers';

interface MapViewState {
  /** Preserve the viewport when the workspace moves the map into another pane. */
  camera: MapCameraState | null;
  category: MapCategory;
  onlyCurrentCategory: boolean;
}

export const useMapViewStore = create<MapViewState>(() => ({
  camera: null,
  category: 'flights',
  onlyCurrentCategory: true,
}));

export function selectMapCategory(category: MapCategory) {
  useMapViewStore.setState({ category });
}

export function mapCategoryVisibility(category: MapCategory, onlyCurrentCategory: boolean) {
  return {
    flights: !onlyCurrentCategory || category === 'flights',
    routes: !onlyCurrentCategory || category === 'routes',
  };
}
