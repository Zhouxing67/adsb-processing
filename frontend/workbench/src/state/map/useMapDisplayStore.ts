import { create } from 'zustand';

export type MapCategory = 'flights' | 'routes' | 'layers';

export const useMapDisplayStore = create<{
  category: MapCategory;
  onlyCurrentCategory: boolean;
}>(() => ({ category: 'flights', onlyCurrentCategory: true }));

export function selectMapCategory(category: MapCategory) {
  useMapDisplayStore.setState({ category });
}

export function mapCategoryVisibility(category: MapCategory, onlyCurrentCategory: boolean) {
  return {
    flights: !onlyCurrentCategory || category === 'flights',
    routes: !onlyCurrentCategory || category === 'routes',
  };
}
