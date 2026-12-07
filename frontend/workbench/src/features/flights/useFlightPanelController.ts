import { api } from '@/api/client';
import type { FlightItem } from '@/api/types';
import { useMatchIssues, useStandClusters } from '@/api/useWorkbenchQueries';
import { isAborted } from '@/features/map/mapEntries';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useFilteredSelection } from '@/features/shared/useFilteredSelection';
import { usePageRecovery } from '@/features/shared/usePageRecovery';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useMatchIssueMutation } from './useMatchIssueMutation';

import type { TableSortState } from '@/components/ui/workbench-shell';
import { cycleTableSort } from '@/components/ui/workbench-shell';
import { useMapBatchLoader } from '@/features/map/useMapBatchLoader';
import { copyToClipboard } from '@/lib/clipboard';
import type { FlightFilters, FlightSortColumn } from '@/state/flights/storage';
import { defaultFlightFilters, patchStoredFlightState, readStoredFlightState } from '@/state/flights/storage';
import { matchSelectionActions, useMatchSelectionStore } from '@/state/flights/useMatchSelectionStore';
import type { MapFlightInput } from '@/state/map/useMapLayerStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import type { ConfirmDialogState } from './FlightConfirmDialog';
import {
  buildFlightFilterChips,
  countAdvancedFlightFilters,
  buildFlightQueryParams as paramsFor,
} from './flightFilterHelpers';
import { flightQueryKeys } from '@/api/flightQueries';

import type { FlightPanelProps } from './flightPanelTypes';

type ControllerOptions = Required<Pick<FlightPanelProps, 'active' | 'splitView' | 'onOpenDetail' | 'submitMatches'>>;

export function useFlightPanelController({ active, splitView, onOpenDetail, submitMatches }: ControllerOptions) {
  const { issueKeys, issuesLoaded } = useMatchIssues();
  const clusters = useStandClusters();
  const mapFlights = useMapLayerStore(store => store.flightsLayer.entries);
  const matchSelection = useMatchSelectionStore(store => store.matchSelection);
  const queryClient = useQueryClient();
  const { loadFlight, loadFlightsBatch } = useMapEntries();

  const saved = useMemo(readStoredFlightState, []);
  const initialFilters = useMemo(() => {
    const raw = saved.filters as (Partial<FlightFilters> & { clusterId?: number | null }) | undefined;
    const clusterIds = Array.isArray(raw?.clusterIds)
      ? raw.clusterIds
      : typeof raw?.clusterId === 'number'
        ? [raw.clusterId]
        : [];
    return {
      ...defaultFlightFilters,
      ...saved.filters,
      clusterIds,
      stands: saved.filters?.stands ?? [],
      runways: saved.filters?.runways ?? [],
    };
  }, [saved]);
  const [filters, setFilters] = useState<FlightFilters>(initialFilters);
  const [page, setPage] = useState(Number.isInteger(saved.page) && saved.page! > 0 ? saved.page! : 1);
  const [pageSize, setPageSize] = useState(
    Number.isInteger(saved.pageSize) && saved.pageSize! > 0 ? saved.pageSize! : 20,
  );
  const [sort, setSort] = useState<TableSortState<FlightSortColumn>>(() => ({
    sortBy: saved.sortBy === 'point_count' || saved.sortBy === 'start_time' ? saved.sortBy : null,
    sortDir: saved.sortDir === 'asc' ? 'asc' : 'desc',
  }));
  const [error, setError] = useState('');
  const [confirmDialog, setConfirmDialog] = useState<ConfirmDialogState>(null);
  const { updateIssues, isPending: mutatingIssues } = useMatchIssueMutation();

  const mounted = useRef(true);
  const standClusters = useMemo(() => clusters ?? [], [clusters]);
  const queryParams = useMemo(
    () => paramsFor(filters, standClusters, page, pageSize, sort),
    [filters, standClusters, page, pageSize, sort],
  );
  const catalogueQuery = useQuery({
    queryKey: flightQueryKeys.catalogue(queryParams),
    queryFn: ({ signal }) => api.catalogue(queryParams, signal),
    enabled: active,
    placeholderData: keepPreviousData,
  });
  const catalogue = catalogueQuery.data ?? null;
  const loading = catalogueQuery.isFetching;
  const pageError = usePageRecovery(catalogueQuery.error, setPage);
  const catalogueError = catalogueQuery.error && !pageError
    ? catalogueQuery.error instanceof Error ? catalogueQuery.error.message : '航班目录加载失败'
    : '';
  const invalidateCatalogues = useCallback(
    async () => {
      await queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() });
    },
    [queryClient],
  );

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => setError(''), [queryParams]);

  useEffect(() => {
    patchStoredFlightState({ filters, page, pageSize, sortBy: sort.sortBy, sortDir: sort.sortDir });
  }, [filters, page, pageSize, sort]);

  const toggleSort = useCallback((column: FlightSortColumn) => {
    setSort(current => cycleTableSort(current, column));
    setPage(1);
  }, []);

  const mutateIssues = async (mode: 'add' | 'remove') => {
    const keys = [...matchSelection];
    if (!keys.length) return;
    const res = await updateIssues({ mode, keys });
    if (res) showStatus(mode === 'add'
      ? `异常归档完成：新增 ${res.inserted} 条，已存在 ${res.existing} 条`
      : `已从异常归档移出 ${res.deleted} 条航班`);
  };

  const applyFilters = useCallback((nextFilters: FlightFilters) => {
    setError('');
    setFilters(nextFilters);
    setPage(1);
  }, []);

  const resetFilters = useCallback(() => {
    const value = { ...defaultFlightFilters, maximum: catalogue?.dataset_max_points ?? null };
    setFilters(value);
    setPage(1);
    setError('');
  }, [catalogue?.dataset_max_points]);

  const applyFilterPatch = useCallback(
    (patch: Partial<FlightFilters>) => {
      setFilters(current => ({ ...current, ...patch }));
      setPage(1);
      setError('');
    },
    [],
  );

  const toggleMap = useCallback(async (item: FlightItem) => {
    if (useMapLayerStore.getState().flightsLayer.entries.has(item.flight_key)) {
      mapActions.setFlight({ key: item.flight_key, value: null });
      return;
    }
    try {
      const value = await loadFlight({ flight_key: item.flight_key, label: item.flight_id });
      if (!mounted.current) return;
      mapActions.setFlight({ key: item.flight_key, value });
    } catch (failure) {
      if (mounted.current && !isAborted(failure)) setError(failure instanceof Error ? failure.message : '轨迹加载失败');
    }
  }, [loadFlight]);

  const pageScope = useMemo(
    () => JSON.stringify(paramsFor(filters, standClusters, 1, pageSize, sort)),
    [filters, standClusters, pageSize, sort],
  );

  const mapLoader = useMapBatchLoader<{ flight_key: string; label?: string }, MapFlightInput>({
    kind: 'flights',
    pageScope,
    unitLabel: '航班',
    page,
    totalPages: catalogue?.total_pages ?? 0,
    getKey: item => item.flight_key,
    fetchEntry: loadFlight,
    fetchBatch: loadFlightsBatch,
    batchSize: 300,
    onCommitAdd: entries => mapActions.addFlights({ entries }),
    onCommitReplace: entries =>
      mapActions.replaceFlights({ entries, isolateFirst: true, preserveView: splitView }),
    onCommitPage: setPage,
    fetchPage: async targetPage => {
      const targetParams = paramsFor(filters, standClusters, targetPage, pageSize, sort);
      const nextCatalogue = await queryClient.fetchQuery({
        queryKey: flightQueryKeys.catalogue(targetParams),
        queryFn: ({ signal }) => api.catalogue(targetParams, signal),
      });
      return {
        items: nextCatalogue.items.map(item => ({ flight_key: item.flight_key, label: item.flight_id })),
        page: nextCatalogue.page || targetPage,
      };
    },
    onError: setError,
  });

  const addSelectedToMap = () => {
    const pending = [...matchSelection]
      .filter(key => !mapFlights.has(key))
      .map(flight_key => ({ flight_key }));
    if (!pending.length) {
      if (matchSelection.size > 0) {
        mapActions.fitFlights({ preserveView: splitView });
        showStatus(`所选 ${matchSelection.size} 条航班均已在地图中`);
      }
      return;
    }
    mapLoader.addItems(pending);
  };

  const saveStand = useCallback(async (flightKey: string, standValue: string | null) => {
    try {
      await api.updateStand(flightKey, standValue);
      mapActions.invalidateFlightMatches({ flightKeys: [flightKey] });
      await Promise.all([
        invalidateCatalogues(),
        queryClient.invalidateQueries({ queryKey: [...flightQueryKeys.details(), flightKey] }),
        queryClient.invalidateQueries({ queryKey: flightQueryKeys.geometry(flightKey) }),
      ]);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '机位保存失败');
    }
  }, [invalidateCatalogues, queryClient]);

  const batchSaveStand = useCallback(async (standValue: string | null) => {
    const keys = [...useMatchSelectionStore.getState().matchSelection];
    if (!keys.length) return;
    try {
      const result = await api.updateStandsBatch(keys, standValue);
      mapActions.invalidateFlightMatches({ flightKeys: keys });
      await Promise.all([
        invalidateCatalogues(),
        queryClient.invalidateQueries({ queryKey: flightQueryKeys.details() }),
        queryClient.invalidateQueries({ queryKey: flightQueryKeys.geometries() }),
      ]);
      showStatus(`已更新 ${result.updated} 条航班机位`);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '批量修改机位失败');
    }
  }, [invalidateCatalogues, queryClient]);

  const requestSubmit = useCallback((keys = [...useMatchSelectionStore.getState().matchSelection], force = false) => {
    if (!keys.length) return;
    setConfirmDialog({ kind: 'match', keys, force });
  }, []);

  const handleToggleMatch = useCallback((key: string, checked: boolean) => {
    matchSelectionActions.toggleMatch({ key, checked });
  }, []);

  const handleOpenDetailRow = useCallback((flightKey: string) => {
    void onOpenDetail(flightKey, setError);
  }, [onOpenDetail]);

  const handleToggleMapRow = useCallback((item: FlightItem) => {
    void toggleMap(item);
  }, [toggleMap]);

  const handleFocusFlightRow = useCallback((flightKey: string) => {
    mapActions.focusFlight({ key: flightKey, preserveView: splitView });
  }, [splitView]);

  const handleRetryMatchRow = useCallback((flightKey: string) => {
    requestSubmit([flightKey], true);
  }, [requestSubmit]);

  const handleCopyFlightId = useCallback((flightId: string) => {
    void copyToClipboard(flightId).then(
      () => showStatus(`已复制航班 ID：${flightId}`),
      () => showError('复制到剪贴板失败'),
    );
  }, []);

  const executeConfirm = async () => {
    const dialog = confirmDialog;
    setConfirmDialog(null);
    if (!dialog || dialog.kind !== 'match') return;
    try {
      await submitMatches(dialog.keys, dialog.force);
      await invalidateCatalogues();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '任务提交失败');
    }
  };

  const allPageSelected = useMemo(
    () => Boolean(catalogue?.items.length) && catalogue!.items.every(item => matchSelection.has(item.flight_key)),
    [catalogue, matchSelection],
  );

  const selectionParams = paramsFor(filters, standClusters);
  const filteredSelection = useFilteredSelection({
    queryKey: flightQueryKeys.filteredSelection(selectionParams),
    fetchKeys: async signal => {
      const result = await api.filteredFlights(selectionParams, signal);
      return { keys: result.flight_keys, count: result.count };
    },
    selected: matchSelection, allPageSelected,
    pageCount: catalogue?.items.length ?? 0, total: catalogue?.total ?? 0, unitLabel: '航班',
    merge: matchSelectionActions.mergeSelection, remove: matchSelectionActions.removeSelection, onError: setError,
  });

  const datasetMax = catalogue?.dataset_max_points ?? null;
  const advancedActiveCount = useMemo(
    () => countAdvancedFlightFilters(filters, datasetMax),
    [filters, datasetMax],
  );
  const activeChips = useMemo(
    () => buildFlightFilterChips(filters, datasetMax, standClusters, applyFilterPatch),
    [filters, datasetMax, standClusters, applyFilterPatch],
  );

  return {
    standClusters, catalogue, filters, error, setError, catalogueError,
    issueKeys, issuesLoaded, advancedActiveCount, activeChips,
    applyFilters, resetFilters, matchSelection, allPageSelected, allResultsChecked: filteredSelection.checked,
    mutatingIssues, mapLoader, toggleFiltered: filteredSelection.toggle,
    mutateIssues, addSelectedToMap, page, requestSubmit, loading,
    sort, toggleSort, mapFlights, handleToggleMatch, saveStand, batchSaveStand,
    handleOpenDetailRow, handleToggleMapRow, handleFocusFlightRow, handleRetryMatchRow, handleCopyFlightId,
    pageSize, setPage, setPageSize, confirmDialog, setConfirmDialog,
    executeConfirm,
  };
}
