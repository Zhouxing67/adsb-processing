import { useRetainedFlightRows } from './useRetainedFlightRows';
import { useTableMemory } from '@/features/shared/useTableMemory';
import { api } from '@/api/client';
import type { FlightItem } from '@/api/types';
import { useMatchIssues, useStandClusters, useWorkbenchState } from '@/api/useWorkbenchQueries';
import { isAborted } from '@/features/map/mapEntries';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useFilteredSelection } from '@/features/shared/useFilteredSelection';
import { usePageRecovery } from '@/features/shared/usePageRecovery';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useMatchIssueMutation } from './useMatchIssueMutation';

import { cycleTableSort } from '@/components/ui/workbench-shell';
import { useMapBatchLoader } from '@/features/map/useMapBatchLoader';
import { copyToClipboard } from '@/lib/clipboard';
import type { FlightFilters, FlightSortColumn } from '@/state/flights/storage';
import { defaultFlightFilters } from '@/state/flights/storage';
import { matchSelectionActions, useMatchSelectionStore } from '@/state/flights/useMatchSelectionStore';
import type { MapFlightInput } from '@/state/map/useMapLayerStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import type { ConfirmDialogState } from './FlightConfirmDialog';
import {
  buildFlightFilterChips,
  countAdvancedFlightFilters,
  buildFlightQueryParams as paramsFor,
} from './flightFilterHelpers';
import {
  flightQueryKeys,
  invalidateAfterStandUpdate,
  updateStandsInBatches,
} from '@/api/flightQueries';

import type { FlightPanelProps } from './flightPanelTypes';

const FLIGHT_SORT_COLUMNS: readonly FlightSortColumn[] = ['point_count', 'start_time'];

type ControllerOptions = Required<Pick<FlightPanelProps, 'active' | 'splitView' | 'onOpenDetail' | 'submitMatches'>>;

export function useFlightPanelController({ active, splitView, onOpenDetail, submitMatches }: ControllerOptions) {
  const { issueKeys, issuesLoaded } = useMatchIssues();
  const clusters = useStandClusters();
  const mapFlights = useMapLayerStore(store => store.flightsLayer.entries);
  const matchSelection = useMatchSelectionStore(store => store.matchSelection);
  const queryClient = useQueryClient();
  const { loadFlight, loadFlightsBatch } = useMapEntries();

  const graph = useWorkbenchState()?.graph_id;
  const { filters, setFilters, page, setPage: setStoredPage, pageSize, setPageSize, sort, setSort } = useTableMemory(
    'flights', graph, defaultFlightFilters, FLIGHT_SORT_COLUMNS,
  );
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
    enabled: active && Boolean(graph),
    placeholderData: keepPreviousData,
  });
  const catalogue = catalogueQuery.data ?? null;
  const loading = catalogueQuery.isFetching;
  const pageError = usePageRecovery(catalogueQuery.error, setStoredPage);
  const catalogueError = catalogueQuery.error && !pageError
    ? catalogueQuery.error instanceof Error ? catalogueQuery.error.message : '航班目录加载失败'
    : '';
  const retentionScope = JSON.stringify([graph, paramsFor(filters, standClusters), pageSize, sort]);
  const retained = useRetainedFlightRows(retentionScope, catalogue?.items ?? [], paramsFor(filters, standClusters));
  const clearRetained = retained.clear;
  const captureRetained = retained.capture;
  const setPage = useCallback((next: number) => {
    clearRetained();
    setStoredPage(next);
  }, [clearRetained, setStoredPage]);
  const refreshCatalogue = useCallback(async () => {
    clearRetained();
    await queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() });
  }, [clearRetained, queryClient]);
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
    selected: matchSelection, unitLabel: '航班',
    revision: catalogueQuery.dataUpdatedAt, refreshing: catalogueQuery.isFetching || catalogueQuery.isError,
    scope: catalogue?.graph_id, clear: () => matchSelectionActions.setSelection([]),
    merge: matchSelectionActions.mergeSelection, remove: matchSelectionActions.removeSelection, onError: setError,
  });

  const getSelected = filteredSelection.getSelected;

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

  const toggleSort = useCallback((column: FlightSortColumn) => {
    setSort(current => cycleTableSort(current, column));
    setPage(1);
  }, [setPage, setSort]);

  const mutateIssues = async (mode: 'add' | 'remove') => {
    const keys = getSelected();
    if (!keys?.length) return;
    const res = await updateIssues({ mode, keys });
    if (res) showStatus(mode === 'add'
      ? `异常归档完成：新增 ${res.inserted} 条，已存在 ${res.existing} 条`
      : `已从异常归档移出 ${res.deleted} 条航班`);
  };

  const applyFilters = useCallback((nextFilters: FlightFilters) => {
    setError('');
    setFilters(nextFilters);
    setPage(1);
  }, [setFilters, setPage]);

  const resetFilters = useCallback(() => {
    const value = { ...defaultFlightFilters, maximum: catalogue?.dataset_max_points ?? null };
    setFilters(value);
    setPage(1);
    setError('');
  }, [catalogue?.dataset_max_points, setFilters, setPage]);

  const applyFilterPatch = useCallback(
    (patch: Partial<FlightFilters>) => {
      setFilters(current => ({ ...current, ...patch }));
      setPage(1);
      setError('');
    },
    [setFilters, setPage],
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
    const keys = getSelected();
    if (!keys?.length) return;
    const pending = keys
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
      const retain = captureRetained(flightKey);
      await api.updateStand(flightKey, standValue);
      retain();
      await invalidateAfterStandUpdate(queryClient, [flightKey]);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '机位保存失败');
      throw failure;
    }
  }, [queryClient, captureRetained]);

  const batchSaveStand = useCallback(async (standValue: string | null) => {
    const keys = getSelected();
    if (!keys) throw new Error('选择尚未校验');
    if (!keys.length) return;
    const { updated, completedKeys, failedError } = await updateStandsInBatches(keys, standValue);
    if (completedKeys.length > 0) {
      await invalidateAfterStandUpdate(queryClient, completedKeys);
    }
    if (failedError !== null) {
      const message = failedError instanceof Error ? failedError.message : '批量修改机位失败';
      matchSelectionActions.removeSelection(completedKeys);
      setError(updated > 0 ? `已更新 ${updated} 条航班机位，剩余批次失败：${message}` : message);
      throw new Error(message);
    }
    showStatus(`已更新 ${updated} 条航班机位`);
  }, [queryClient, getSelected]);

  const requestSubmit = useCallback((requestedKeys?: string[], force = false) => {
    const keys = requestedKeys ?? getSelected();
    if (!keys?.length) return;
    setConfirmDialog({ kind: 'match', keys, force, selectionBased: requestedKeys === undefined });
  }, [getSelected]);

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
      const selected = dialog.selectionBased ? getSelected() : dialog.keys;
      if (selected === null) return;
      const keys = dialog.keys.filter(key => selected.includes(key));
      if (!keys.length) return;
      await submitMatches(keys, dialog.force);
      await invalidateCatalogues();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '任务提交失败');
    }
  };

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
    standClusters, catalogue, displayRows: retained.rows, refreshCatalogue, filters, error: error || retained.error, setError, catalogueError,
    issueKeys, issuesLoaded, advancedActiveCount, activeChips,
    applyFilters, resetFilters, matchSelection, allPageSelected, allResultsChecked: filteredSelection.checked,
    mutatingIssues, mapLoader, toggleFiltered: filteredSelection.toggle,
    mutateIssues, addSelectedToMap, page, requestSubmit, loading,
    sort, toggleSort, mapFlights, handleToggleMatch, saveStand, batchSaveStand,
    handleOpenDetailRow, handleToggleMapRow, handleFocusFlightRow, handleRetryMatchRow, handleCopyFlightId,
    pageSize, setPage, setPageSize, confirmDialog, setConfirmDialog,
    executeConfirm, selectionBlocked: filteredSelection.blocked, getSelected: filteredSelection.getSelected,
  };
}
