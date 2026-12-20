import { formatFlightLabel } from '@/domain/features';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useFlightFieldUpdateProcess } from './useFlightFieldUpdateProcess';
import { runwayFieldUpdate, standFieldUpdate } from './flightFieldUpdates';
import { useRetainedFlightRows } from './useRetainedFlightRows';
import { useTableMemory } from '@/features/shared/useTableMemory';
import { api } from '@/api/client';
import type { FlightItem } from '@/api/types';
import { useStandClusters, useWorkbenchGraph } from '@/api/useWorkbenchQueries';
import { FLIGHT_BATCH_SIZE, isAborted } from '@/features/map/mapEntries';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useFilteredSelection } from '@/features/shared/useFilteredSelection';
import { useFlightCatalogue } from './useFlightCatalogue';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useQueryClient } from '@tanstack/react-query';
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
} from '@/api/flightQueries';

const FLIGHT_SORT_COLUMNS: readonly FlightSortColumn[] = ['flight_number', 'stand', 'runway', 'point_count', 'start_time'];

interface ControllerOptions {
  active: boolean;
  splitView: boolean;
  onOpenDetail(flightKey: string, onError?: (message: string) => void): Promise<void>;
  tracking?: boolean;
  submitMatches(keys: string[], force: boolean): Promise<void>;
}

export function useFlightPanelController({ active, splitView, onOpenDetail, submitMatches, tracking = false }: ControllerOptions) {
  const clusters = useStandClusters();
  const mapFlights = useMapLayerStore(store => store.flightsLayer.entries);
  const matchSelection = useMatchSelectionStore(store => store.matchSelection);
  const queryClient = useQueryClient();
  const { loadFlight, loadFlightsBatch } = useMapEntries();

  const { graphId: graph, error: graphError } = useWorkbenchGraph();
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
  const catalogueQuery = useFlightCatalogue(queryParams, setStoredPage, {
    enabled: active && Boolean(graph),
  });
  const changePage = catalogueQuery.changePage;
  const catalogue = catalogueQuery.data ?? null;
  const loading = catalogueQuery.isFetching;
  const pageError = catalogueQuery.pageError;
  const catalogueError = graphError?.message || (catalogueQuery.error && !pageError
    ? catalogueQuery.error instanceof Error ? catalogueQuery.error.message : '航班目录加载失败'
    : '');
  const selectionParams = paramsFor(filters, standClusters);
  const retentionScope = JSON.stringify([graph, selectionParams, pageSize, sort]);
  const retained = useRetainedFlightRows(retentionScope, catalogue?.items ?? [], catalogueQuery.isSuccess && !catalogueQuery.isPlaceholderData && !loading);
  const clearRetained = retained.clear;
  const setPage = useCallback((next: number) => {
    clearRetained();
    changePage(next);
  }, [clearRetained, changePage]);
  const refreshCatalogue = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() });
  }, [queryClient]);
  const allPageSelected = useMemo(
    () => Boolean(catalogue?.items.length) && catalogue!.items.every(item => matchSelection.has(item.flight_key)),
    [catalogue, matchSelection],
  );

  const filteredSelection = useFilteredSelection({
    queryKey: flightQueryKeys.filteredSelection(selectionParams),
    fetchKeys: async signal => {
      const result = await api.filteredFlights(selectionParams, signal);
      return { keys: result.flight_keys, count: result.count };
    },
    selected: matchSelection, unitLabel: '航班', measureWord: '架次',
    revision: catalogueQuery.dataUpdatedAt, refreshing: catalogueQuery.isFetching || catalogueQuery.isError,
    scope: catalogue?.graph_id, clear: () => matchSelectionActions.setSelection([]),
    merge: matchSelectionActions.mergeSelection, remove: matchSelectionActions.removeSelection, onError: setError,
  });

  const getSelected = filteredSelection.getSelected;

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
      ? `异常归档：新增 ${res.inserted} 架次，已存在 ${res.existing} 架次`
      : `已从异常归档移出 ${res.deleted} 架次航班`);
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

  const mapLoader = useMapBatchLoader<{ flight_key: string; label?: string }, MapFlightInput>({
    domain: 'flights',
    unitLabel: '航班',
    measureWord: '架次',
    fetchBatch: loadFlightsBatch,
    batchSize: FLIGHT_BATCH_SIZE,
    onCommitAdd: entries => mapActions.addFlights({ entries: entries.filter(({ key }) => !useMapLayerStore.getState().flightsLayer.entries.has(key)) }),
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
        showStatus(`所选 ${matchSelection.size} 架次航班均已在地图中`);
      }
      return;
    }
    mapLoader.addItems(pending);
  };

  const pendingPageItems = retained.rows
    .filter(({ item }) => !mapFlights.has(item.flight_key))
    .map(({ item }) => ({ flight_key: item.flight_key, label: formatFlightLabel(item) }));
  const canAppendPage = !loading && pendingPageItems.length > 0 && !mapLoader.addingProgress && !mapLoader.confirmDialog;
  const appendPageToMap = () => { if (canAppendPage) mapLoader.addItems(pendingPageItems); };

  const standUpdate = useFlightFieldUpdateProcess(standFieldUpdate, {
    onError: setError,
    clearError: () => setError(''),
    onPartialFailure: result => matchSelectionActions.removeSelection(result.completedKeys),
  });
  const saveStand = standUpdate.saveOne;
  const saveManyStands = standUpdate.saveMany;
  const batchSaveStand = useCallback(async (standValue: string | null) => {
    const keys = getSelected();
    if (!keys) throw new Error('选择尚未校验');
    if (keys.length) await saveManyStands(keys, standValue);
  }, [getSelected, saveManyStands]);

  const runwayUpdate = useFlightFieldUpdateProcess(runwayFieldUpdate, {
    onError: setError,
    clearError: () => setError(''),
    onPartialFailure: result => matchSelectionActions.removeSelection(result.completedKeys),
  });
  const saveRunway = runwayUpdate.saveOne;
  const saveManyRunways = runwayUpdate.saveMany;
  const batchSaveRunway = useCallback(async (runwayValue: string | null) => {
    const keys = getSelected();
    if (!keys) throw new Error('选择尚未校验');
    if (keys.length) await saveManyRunways(keys, runwayValue);
  }, [getSelected, saveManyRunways]);

  const requestSubmit = useCallback((requestedKeys?: string[], force = false) => {
    const keys = requestedKeys ?? getSelected();
    if (!keys?.length) return;
    setConfirmDialog({ kind: 'match', keys, force, selectionBased: requestedKeys === undefined });
  }, [getSelected]);

  const handleToggleMatch = useCallback((key: string, checked: boolean) => {
    matchSelectionActions.toggleMatch({ key, checked });
  }, []);

  const openCurrentDetail = useCallback((flightKey: string) => {
    void onOpenDetail(flightKey, setError);
  }, [onOpenDetail]);

  const handleOpenDetailRow = useCallback((flightKey: string) => {
    useFlightInspectionStore.getState().start(flightKey);
    openCurrentDetail(flightKey);
  }, [openCurrentDetail]);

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
      let keys = dialog.keys;
      if (dialog.selectionBased) {
        const selected = getSelected();
        if (selected === null) return;
        const allowed = new Set(selected);
        keys = keys.filter(key => allowed.has(key));
      }
      if (!keys.length) return;
      await submitMatches(keys, dialog.force);
      await refreshCatalogue();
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
    tracking,
    appendPageToMap, canAppendPage, clearRetained, standClusters, catalogue, displayRows: retained.rows, refreshCatalogue, filters, error: error || retained.error, setError, catalogueError,
    advancedActiveCount, activeChips,
    applyFilters, resetFilters, matchSelection, allPageSelected, allResultsChecked: filteredSelection.checked, resultsDisabled: filteredSelection.resultsDisabled,
    mutatingIssues, mapLoader, toggleFiltered: filteredSelection.toggle,
    mutateIssues, addSelectedToMap, page, requestSubmit, loading,
    sort, toggleSort, mapFlights, handleToggleMatch, saveStand, batchSaveStand, saveRunway, batchSaveRunway,
    openCurrentDetail, handleOpenDetailRow, handleToggleMapRow, handleFocusFlightRow, handleRetryMatchRow, handleCopyFlightId,
    pageSize, setPage, setPageSize, confirmDialog, setConfirmDialog,
    executeConfirm, selectionBlocked: filteredSelection.blocked, getSelected: filteredSelection.getSelected,
  };
}
