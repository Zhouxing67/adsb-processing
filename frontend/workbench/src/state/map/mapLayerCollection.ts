export interface FocusRequest {
  key: string;
  seq: number;
}

export interface MapLayerCollection<TEntry extends { slot: number }> {
  entries: Map<string, TEntry>;
  highlighted: FocusRequest | null;
}

export type MapLayerInput<TEntry extends { slot: number }> = Omit<TEntry, 'slot'> & {
  slot?: number;
};

function allocateFreeSlot(map: Map<string, { slot: number }>): number {
  const used = new Set<number>();
  map.forEach(entry => used.add(entry.slot));
  let slot = 0;
  while (used.has(slot)) slot += 1;
  return slot;
}

export function createMapLayerCollection<TEntry extends { slot: number }>(): MapLayerCollection<TEntry> {
  return {
    entries: new Map(),
    highlighted: null,
  };
}

export function upsertLayerEntry<TEntry extends { slot: number }>(
  collection: MapLayerCollection<TEntry>,
  key: string,
  value: MapLayerInput<TEntry> | null,
): MapLayerCollection<TEntry> {
  const next = new Map(collection.entries);
  if (value) {
    const existing = next.get(key);
    const slot = value.slot ?? existing?.slot ?? allocateFreeSlot(next);
    next.set(key, { ...value, slot } as TEntry);
  } else {
    next.delete(key);
  }
  return {
    ...collection,
    entries: next,
  };
}

export function addLayerBatch<TEntry extends { slot: number }>(
  collection: MapLayerCollection<TEntry>,
  items: Array<{ key: string; value: MapLayerInput<TEntry> }>,
): MapLayerCollection<TEntry> {
  if (!items.length) return collection;
  const next = new Map(collection.entries);
  items.forEach(({ key, value }) => {
    const existing = next.get(key);
    const slot = value.slot ?? existing?.slot ?? allocateFreeSlot(next);
    next.set(key, { ...value, slot } as TEntry);
  });
  return {
    ...collection,
    entries: next,
  };
}

export function replaceLayerBatch<TEntry extends { slot: number }>(
  collection: MapLayerCollection<TEntry>,
  items: Array<{ key: string; value: MapLayerInput<TEntry> }>,
): MapLayerCollection<TEntry> {
  const next = new Map<string, TEntry>();
  items.forEach(({ key, value }, index) => {
    next.set(key, { ...value, slot: value.slot ?? index } as TEntry);
  });
  return {
    ...collection,
    entries: next,
    highlighted: null,
  };
}

export function removeLayerBatch<TEntry extends { slot: number }>(
  collection: MapLayerCollection<TEntry>,
  keys: string[],
): MapLayerCollection<TEntry> {
  if (!keys.length) return collection;
  const next = new Map(collection.entries);
  const removed = new Set(keys);
  removed.forEach(key => next.delete(key));
  return {
    ...collection,
    entries: next,
  };
}

export function clearLayerCollection<TEntry extends { slot: number }>(
  collection: MapLayerCollection<TEntry>,
): MapLayerCollection<TEntry> {
  return {
    ...collection,
    entries: new Map(),
    highlighted: null,
  };
}

export function highlightLayerEntry<TEntry extends { slot: number }>(
  collection: MapLayerCollection<TEntry>,
  key: string | null,
): MapLayerCollection<TEntry> {
  return {
    ...collection,
    highlighted: key ? { key, seq: (collection.highlighted?.seq ?? 0) + 1 } : null,
  };
}
