import { flightFilterConflict } from '@/domain/flightFilterCompatibility';
import type { FlightCatalogueQuery } from '@/api/client';
import type { FlightCatalogue, StandCluster } from '@/api/types';
import type { TableSortState } from '@/components/ui/workbench-shell';
import { formatClusterLabel, resolveEffectiveStands } from '@/domain/features';
import {
  OD_FIELD_LABELS, OD_STATE_LABELS, MATCH_CONFLICT_LABELS,
  MATCH_FAILURE_TYPE_LABELS as failureTypeLabels,
  MOVEMENT_LABELS as movementLabels,
  MATCH_STATUS_LABELS as statusLabels,
} from '@/domain/palette';
import type { FlightFilters, FlightSortColumn } from '@/state/flights/storage';
import type { DraftFilters } from './FlightFilterBar';

export function toFlightDraft(value: FlightFilters): DraftFilters {
  return {
    ...value,
    minimum: String(value.minimum),
    maximum: value.maximum === null ? '' : String(value.maximum),
  };
}

export function buildFlightQueryParams(
  filters: FlightFilters,
  standClusters: StandCluster[],
  page?: number,
  pageSize = 20,
  sort?: TableSortState<FlightSortColumn>,
): FlightCatalogueQuery {
  const effectiveStands = resolveEffectiveStands(
    filters.stands,
    filters.clusterIds,
    standClusters,
  );
  return {
    q: filters.query || undefined,
    route_id: filters.routeId.trim() || undefined,
    movement_type: filters.movement || undefined,
    match_status: filters.status || undefined,
    od_field: filters.odField || undefined,
    od_state: filters.odState || undefined,
    conflict_type: filters.conflictType || undefined,
    failure_type: filters.failureType || undefined,
    min_points: filters.minimum,
    max_points: filters.maximum,
    stands: effectiveStands,
    runways: filters.runways,
    start_date: filters.start || undefined,
    end_date: filters.end || undefined,
    issues_only: filters.issues || undefined,
    rejected_routes_only: filters.rejectedRoutes || undefined,
    invalid_stand_only: filters.invalidStand || undefined,
    sort_by: page !== undefined ? (sort?.sortBy ?? undefined) : undefined,
    sort_dir: page !== undefined && sort?.sortBy ? sort.sortDir : undefined,
    page,
    page_size: page === undefined ? undefined : pageSize,
  };
}

export function validateFlightDraft(
  draft: DraftFilters,
  catalogue: FlightCatalogue | null,
  standClusters: StandCluster[] = [],
): { filters?: FlightFilters; error?: string } {
  const conflict = flightFilterConflict({
    ...draft, stands: resolveEffectiveStands(draft.stands, draft.clusterIds, standClusters),
  });
  if (conflict) return { error: conflict };
  const minText = draft.minimum.trim();
  const maxText = draft.maximum.trim();
  const minimum = minText === '' ? 0 : Number(minText);
  const maximum = maxText === '' ? (catalogue?.dataset_max_points ?? null) : Number(maxText);
  if (
    !Number.isSafeInteger(minimum) ||
    minimum < 0 ||
    (maximum !== null && (!Number.isSafeInteger(maximum) || maximum < 0))
  ) {
    return { error: '观测点数必须是非负整数' };
  }
  if (maximum !== null && minimum > maximum) return { error: '最小观测点数不得大于最大观测点数' };
  if (catalogue && maximum !== null && maximum > catalogue.dataset_max_points) {
    return { error: `最大观测点数不得超过 ${catalogue.dataset_max_points}` };
  }
  if (draft.start && draft.end && draft.start > draft.end) {
    return { error: '起始日期不得晚于终止日期' };
  }
  const minDate = catalogue?.dataset_min_date ?? '';
  const maxDate = catalogue?.dataset_max_date ?? '';
  const isFullDateRange = Boolean(minDate && maxDate) && draft.start === minDate && draft.end === maxDate;
  return {
    filters: {
      ...draft,
      routeId: draft.routeId.trim(),
      minimum,
      maximum,
      start: isFullDateRange ? '' : draft.start,
      end: isFullDateRange ? '' : draft.end,
    },
  };
}

export function countAdvancedFlightFilters(filters: FlightFilters, datasetMax: number | null): number {
  let count = 0;
  if (filters.minimum > 0) count += 1;
  if (filters.maximum !== null && datasetMax !== null && filters.maximum < datasetMax) count += 1;
  if (filters.start || filters.end) count += 1;
  if (filters.issues) count += 1;
  if (filters.rejectedRoutes) count += 1;
  if (filters.invalidStand) count += 1;
  return count;
}

export function buildFlightFilterChips(
  filters: FlightFilters,
  datasetMax: number | null,
  standClusters: StandCluster[],
  applyFilterPatch: (patch: Partial<FlightFilters>) => void,
): Array<{ id: string; label: string; clear: () => void }> {
  const chips: Array<{ id: string; label: string; clear: () => void }> = [];
  if (filters.query) chips.push({ id: 'q', label: `搜索: ${filters.query}`, clear: () => applyFilterPatch({ query: '' }) });
  if (filters.routeId) chips.push({ id: 'routeId', label: `路径 ID: ${filters.routeId}`, clear: () => applyFilterPatch({ routeId: '' }) });
  if (filters.movement) {
    chips.push({ id: 'movement', label: `进出港: ${movementLabels[filters.movement] ?? filters.movement}`, clear: () => applyFilterPatch({ movement: '' }) });
  }
  if (filters.status) {
    chips.push({
      id: 'status',
      label: `状态: ${statusLabels[filters.status] ?? filters.status}`,
      clear: () => applyFilterPatch({ status: '' }),
    });
  }
  if (filters.odField) chips.push({ id: 'odField', label: `缺${OD_FIELD_LABELS[filters.odField]}`, clear: () => applyFilterPatch({ odField: '' }) });
  if (filters.odState) chips.push({ id: 'odState', label: OD_STATE_LABELS[filters.odState], clear: () => applyFilterPatch({ odState: '' }) });
  if (filters.conflictType) {
    chips.push({
      id: 'conflictType',
      label: MATCH_CONFLICT_LABELS[filters.conflictType],
      clear: () => applyFilterPatch({ conflictType: '' }),
    });
  }
  if (filters.failureType) {
    chips.push({
      id: 'failureType',
      label: `失败类型: ${failureTypeLabels[filters.failureType] ?? filters.failureType}`,
      clear: () => applyFilterPatch({ failureType: '' }),
    });
  }
  if (filters.clusterIds.length > 0) {
    const labels = filters.clusterIds.map(id => {
      const cluster = standClusters.find(item => item.c_id === id);
      return cluster ? formatClusterLabel(cluster) : `#${id}`;
    });
    chips.push({
      id: 'clusters',
      label: `机位类: ${labels.join(', ')}`,
      clear: () => applyFilterPatch({ clusterIds: [] }),
    });
  }
  if (filters.stands.length) {
    chips.push({ id: 'stands', label: `机位: ${filters.stands.map(s => s || '空机位').join(', ')}`, clear: () => applyFilterPatch({ stands: [] }) });
  }
  if (filters.runways.length) {
    chips.push({ id: 'runways', label: `跑道: ${filters.runways.map(r => r || '空跑道').join(', ')}`, clear: () => applyFilterPatch({ runways: [] }) });
  }
  if (filters.minimum > 0) chips.push({ id: 'min', label: `观测点 ≥ ${filters.minimum}`, clear: () => applyFilterPatch({ minimum: 0 }) });
  if (filters.maximum !== null && datasetMax !== null && filters.maximum < datasetMax) {
    chips.push({ id: 'max', label: `观测点 ≤ ${filters.maximum}`, clear: () => applyFilterPatch({ maximum: datasetMax }) });
  }
  if (filters.start || filters.end) {
    chips.push({ id: 'date', label: `日期: ${filters.start || '不限'} ~ ${filters.end || '不限'}`, clear: () => applyFilterPatch({ start: '', end: '' }) });
  }
  if (filters.issues) chips.push({ id: 'issues', label: '仅异常归档航班', clear: () => applyFilterPatch({ issues: false }) });
  if (filters.rejectedRoutes) {
    chips.push({ id: 'rejectedRoutes', label: '关联路径已拒绝', clear: () => applyFilterPatch({ rejectedRoutes: false }) });
  }
  if (filters.invalidStand) {
    chips.push({ id: 'invalidStand', label: '无效机位', clear: () => applyFilterPatch({ invalidStand: false }) });
  }
  return chips;
}
