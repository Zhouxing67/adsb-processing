export interface ObservationOrderItem {
  observation_id?: unknown;
  longitude?: unknown;
  latitude?: unknown;
}

export function observationGroupKey(row: ObservationOrderItem): string {
  if (typeof row.longitude === 'number' && typeof row.latitude === 'number') {
    return `${row.longitude},${row.latitude}`;
  }
  return `id:${String(row.observation_id)}`;
}

/**
 * Preview moving the logical point (all rows sharing the selected row's lon/lat)
 * aligned to the target logical point boundary so same-coordinate points stay grouped.
 */
export function previewObservationOrder<T extends ObservationOrderItem>(
  rows: T[],
  selected: string | null,
  target: number | null,
): T[] {
  if (!selected || target === null || target < 0 || target >= rows.length) return rows;
  const selectedIndex = rows.findIndex(row => String(row.observation_id) === selected);
  if (selectedIndex < 0) return rows;

  const movedKey = observationGroupKey(rows[selectedIndex]);
  const movedGroup: T[] = [];
  const remaining: T[] = [];
  let movedStart = rows.length;
  let movedEnd = -1;
  rows.forEach((row, index) => {
    if (observationGroupKey(row) === movedKey) {
      movedGroup.push(row);
      if (index < movedStart) movedStart = index;
      if (index > movedEnd) movedEnd = index;
    } else {
      remaining.push(row);
    }
  });
  if (!remaining.length || (target >= movedStart && target <= movedEnd)) return rows;

  const targetKey = observationGroupKey(rows[target]);
  let groupStart = remaining.length;
  let groupEnd = -1;
  remaining.forEach((row, index) => {
    if (observationGroupKey(row) === targetKey) {
      if (index < groupStart) groupStart = index;
      if (index > groupEnd) groupEnd = index;
    }
  });
  if (groupEnd < 0) return rows;

  const insertAt = target < movedStart ? groupStart : groupEnd + 1;
  const preview = [...remaining.slice(0, insertAt), ...movedGroup, ...remaining.slice(insertAt)];
  const unchanged = preview.every((row, index) => String(row.observation_id) === String(rows[index].observation_id));
  return unchanged ? rows : preview;
}

export function resolveObservationMoveAnchor<T extends ObservationOrderItem>(
  rows: T[],
  selected: string,
): { anchor_id: string; placement: 'before' | 'after' } | null {
  const selectedIndex = rows.findIndex(row => String(row.observation_id) === selected);
  if (selectedIndex < 0) return null;
  const movedKey = observationGroupKey(rows[selectedIndex]);
  let groupStart = rows.length;
  let groupEnd = -1;
  rows.forEach((row, index) => {
    if (observationGroupKey(row) === movedKey) {
      if (index < groupStart) groupStart = index;
      if (index > groupEnd) groupEnd = index;
    }
  });
  if (groupEnd + 1 < rows.length) {
    return { anchor_id: String(rows[groupEnd + 1].observation_id), placement: 'before' };
  }
  if (groupStart > 0) {
    return { anchor_id: String(rows[groupStart - 1].observation_id), placement: 'after' };
  }
  return null;
}
