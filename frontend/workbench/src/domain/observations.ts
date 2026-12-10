export function previewObservationOrder<T extends { observation_id?: unknown }>(rows: T[], selected: string | null, target: number | null): T[] {
  const index = rows.findIndex(row => String(row.observation_id) === selected);
  if (index < 0 || target === null || target === index) return rows;
  const preview = [...rows];
  const [point] = preview.splice(index, 1);
  preview.splice(target, 0, point);
  return preview;
}
