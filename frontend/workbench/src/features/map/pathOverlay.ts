import {
  createEmptyBounds,
  extendBoundsWithGeometry,
  isValidBounds,
  type GeoBounds2D,
} from './deckViewport';

export interface PathFeatureLike {
  geometry: {
    type: string;
    coordinates: unknown;
  };
}

export interface PathCollectionLike<F extends PathFeatureLike = PathFeatureLike> {
  features: F[];
}

export function computeGeoJsonEntriesBounds<T>(
  entries: Map<string, T>,
  focusKey: string | undefined,
  getGeoJson: (entry: T) => unknown,
): GeoBounds2D | null {
  const selected = focusKey && entries.has(focusKey) ? [entries.get(focusKey)!] : [...entries.values()];
  const bounds = createEmptyBounds();
  for (const entry of selected) {
    const collection = getGeoJson(entry) as PathCollectionLike | null | undefined;
    if (!collection?.features) continue;
    for (const feature of collection.features) {
      extendBoundsWithGeometry(bounds, feature.geometry);
    }
  }
  return isValidBounds(bounds) ? bounds : null;
}
