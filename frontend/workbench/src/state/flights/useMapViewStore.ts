import { create } from 'zustand';

export type MapCategory = 'flights' | 'routes' | 'layers';

interface MapViewState {
  category: MapCategory;
  onlyCurrentCategory: boolean;
}

export const useMapViewStore = create<MapViewState>(() => ({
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
