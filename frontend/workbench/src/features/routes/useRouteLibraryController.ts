import { useRetainedRouteRows } from './useRetainedRouteRows';
import { useTableMemory } from '@/features/shared/useTableMemory';
import { api } from '@/api/client';
import type { RouteItem } from '@/api/types';
import { useStandClusters, useWorkbenchGraph } from '@/api/useWorkbenchQueries';
import { isAborted } from '@/features/map/mapEntries';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useFilteredSelection } from '@/features/shared/useFilteredSelection';
import { usePageRecovery } from '@/features/shared/usePageRecovery';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { routeInspectionActions } from '@/state/routes/useRouteInspectionStore';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useState } from 'react';

import { cycleTableSort } from '@/components/ui/workbench-shell';
import { formatRouteOd } from '@/domain/features';
import { ROUTE_STATUS_LABELS as statusLabels } from '@/domain/palette';
import { copyToClipboard } from '@/lib/clipboard';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import type { RouteFilters } from './RouteFilterBar';
import { defaultRouteFilters } from './RouteFilterBar';
import type { RouteSortColumn } from './routeQueries';
import { routeAnomalyOptions, routeQueryKeys } from '@/api/routeQueries';
import { useRouteAnomalies } from '@/state/routes/useRouteAnomalies';
import { routeListParams, routeSelectionParams } from './routeQueries';
import { useRouteBatchSelection } from './useRouteBatchSelection';
import { invalidateRouteCaches, useBatchUpdateRouteReview, useUpdateRouteReview } from './useRouteReviewMutations';

const ROUTE_SORT_COLUMNS: readonly RouteSortColumn[] = ['flight_count', 'total_length_m', 'edge_count'];

export function useRouteLibraryController(active: boolean, splitView: boolean) {
  const clusters = useStandClusters();
  const anomaliesQuery = useRouteAnomalies();
  const routeAnomalyResult = anomaliesQuery.data;
  const mapRoutes = useMapLayerStore(store => store.routesLayer.entries);
  const queryClient = useQueryClient();
  const { loadRoute } = useMapEntries();
  const standClusters = useMemo(() => clusters ?? [], [clusters]);
  const { graphId: graph, error: graphError } = useWorkbenchGraph();
  const { filters, setFilters, page, setPage: setStoredPage, pageSize, setPageSize, sort, setSort } = useTableMemory(
    'routes', graph, defaultRouteFilters, ROUTE_SORT_COLUMNS,
  );
  const [draft, setDraft] = useState<RouteFilters>(filters);
  useEffect(() => { setDraft(filters); }, [filters]);
  const queryParams = useMemo(
    () => routeListParams(filters, standClusters, page, pageSize, sort),
    [filters, standClusters, page, pageSize, sort],
  );

  const routesQuery = useQuery({
    queryKey: routeQueryKeys.library(queryParams),
    queryFn: ({ signal }) => api.routes(queryParams, signal),
    enabled: active && Boolean(graph),
    placeholderData: keepPreviousData,
  });
  const data = routesQuery.data ?? null;
  const loading = routesQuery.isFetching;
  const pageError = usePageRecovery(routesQuery.error, setStoredPage);
  const error = graphError?.message || (routesQuery.error && !pageError
    ? routesQuery.error instanceof Error ? routesQuery.error.message : '路径库加载失败'
    : '');

  const invalidateRoutes = useCallback(() => invalidateRouteCaches(queryClient), [queryClient]);

  const selectionParams = useMemo(() => routeSelectionParams(filters, standClusters), [filters, standClusters]);
  const retained = useRetainedRouteRows(JSON.stringify([graph, selectionParams, pageSize, sort, page]), data?.items ?? [], selectionParams);
  const clearRetained = retained.clear;
  const captureRetained = retained.capture;
  const setPage = useCallback((next: number) => { clearRetained(); setStoredPage(next); }, [clearRetained, setStoredPage]);
  const batch = useRouteBatchSelection({ items: data?.items ?? [], splitView, labelFor: formatRouteOd });

  const filteredSelection = useFilteredSelection({
    queryKey: routeQueryKeys.filteredSelection(selectionParams),
    fetchKeys: async signal => {
      const result = await api.filteredRoutes(selectionParams, signal);
      return { keys: result.route_ids, count: result.count };
    },
    selected: batch.selectedRouteIds, unitLabel: '路径',
    revision: routesQuery.dataUpdatedAt, refreshing: routesQuery.isFetching || routesQuery.isError,
    scope: data?.current_graph_id, clear: batch.clearSelection,
    merge: batch.mergeSelectedIds, remove: batch.removeSelectedIds, onError: showError,
  });

  const getSelected = filteredSelection.getSelected;

  const reviewMutation = useUpdateRouteReview({
    prepare: variables => captureRetained(variables.routeId),
    onSuccess: (updated, variables) => {
      showStatus(variables.note !== undefined
        ? variables.note === null ? '已清空路径备注' : '已更新路径备注'
        : `已更新路径状态为「${statusLabels[updated.status] ?? updated.status}」`);
    },
  });

  const batchReviewMutation = useBatchUpdateRouteReview({
    onSuccess: summary => {
      showStatus(summary.status === null
        ? `已更新 ${summary.updated_count} 条路径备注`
        : `已批量将 ${summary.updated_count} 条路径设为「${statusLabels[summary.status] ?? summary.status}」`);
    },
  });


  const detection = useMutation({
    mutationFn: async (routeIds: string[]) => {
      const options = routeAnomalyOptions(routeIds);
      await queryClient.invalidateQueries({ queryKey: options.queryKey, refetchType: 'none' });
      return queryClient.fetchQuery(options);
    },
    onSuccess: (result, routeIds) => {
      routeInspectionActions.selectAnomalies(routeIds);
      routeInspectionActions.setPanel({ panel: 'anomaliesOpen', value: result.anomalous_count > 0 });
      showStatus(`异常检测完成：${result.checked_count} 条中发现 ${result.anomalous_count} 条明显异常`);
    },
    onError: failure => showError(failure instanceof Error ? failure.message : '异常检测失败'),
  });
  const detectSelectedAnomalies = () => {
    const ids = getSelected()?.sort();
    if (ids?.length) detection.mutate(ids);
  };

  const mapMutation = useMutation({
    mutationFn: (item: RouteItem) => loadRoute({
      route_id: item.route_id, label: formatRouteOd(item), matches_current_graph: item.matches_current_graph,
    }),
  });
  const toggleOnMap = async (item: RouteItem, focus = false) => {
    if (useMapLayerStore.getState().routesLayer.entries.has(item.route_id)) {
      if (focus) mapActions.focusRoute({ routeId: item.route_id, preserveView: splitView });
      else mapActions.setRoute({ routeId: item.route_id, value: null });
      return;
    }
    if (!item.matches_current_graph) {
      showError('该路径属于历史机场图版本，无法在当前地图上渲染');
      return;
    }
    try {
      const entry = await mapMutation.mutateAsync(item);
      mapActions.setRoute({ routeId: item.route_id, value: entry });
      if (focus) mapActions.focusRoute({ routeId: item.route_id, preserveView: splitView });
      else showStatus(`已将路径 ${entry.label} 加入地图`);
    } catch (failure) {
      if (!isAborted(failure)) showError(failure instanceof Error ? failure.message : '路径几何加载失败');
    }
  };

  const filterSameOd = useCallback((item: RouteItem, granularity: 'runway' | 'runway_interface') => {
    const patch: Partial<RouteFilters> = {
      movement: item.movement,
      clusterIds: [],
      stands: [item.stand_ref],
      runways: granularity === 'runway' && item.runway_ref ? [item.runway_ref] : [],
      runwayInterfaceNodes:
        granularity === 'runway_interface' && item.runway_interface_node
          ? [item.runway_interface_node]
          : [],
    };
    setDraft(current => ({ ...current, ...patch }));
    setFilters(current => ({ ...current, ...patch }));
    setPage(1);
  }, [setFilters, setPage]);

  const mutateReviewAsync = reviewMutation.mutateAsync;
  const applyReview = useCallback(async (routeId: string, status: string, note?: string | null): Promise<boolean> => {
    try {
      await mutateReviewAsync({ routeId, status, note });
      return true;
    } catch {
      return false;
    }
  }, [mutateReviewAsync]);

  const mutateBatchReviewAsync = batchReviewMutation.mutateAsync;
  const applyBatchReview = useCallback(async (status: string | null, note?: string | null): Promise<boolean> => {
    const routeIds = getSelected();
    if (!routeIds?.length) return false;
    try {
      await mutateBatchReviewAsync({ routeIds, status, note });
      return true;
    } catch {
      return false;
    }
  }, [getSelected, mutateBatchReviewAsync]);

  const applyFilters = () => {
    setPage(1);
    setFilters(draft);
  };

  const applyImmediatePatch = (patch: Partial<RouteFilters>) => {
    setDraft(current => ({ ...current, ...patch }));
    setFilters(current => ({ ...current, ...patch }));
    setPage(1);
  };

  const resetFilters = () => {
    setDraft(defaultRouteFilters);
    setFilters(defaultRouteFilters);
    setPage(1);
  };

  const totalAllStatuses = useMemo(
    () => Object.values(data?.status_counts ?? {}).reduce((sum, count) => sum + count, 0),
    [data],
  );

  const anomalousIdSet = useMemo(
    () => new Set((routeAnomalyResult?.items ?? []).map(item => item.route_id)),
    [routeAnomalyResult],
  );

  const toggleSort = useCallback((column: RouteSortColumn) => {
    setSort(current => cycleTableSort(current, column));
    setPage(1);
  }, [setPage, setSort]);

  const openRouteFlights = useCallback((routeId: string) => {
    routeInspectionActions.inspectFlights(routeId);
  }, []);

  const copyRouteId = useCallback((routeId: string) => {
    void copyToClipboard(routeId).then(
      () => showStatus(`已复制路径 ID：${routeId}`),
      () => showError('复制到剪贴板失败'),
    );
  }, []);

  const canAppendPage = !loading && !batch.addingProgress && !batch.confirmDialog
    && retained.rows.some(({ item }) => item.matches_current_graph && !mapRoutes.has(item.route_id));
  const appendPageToMap = () => { if (canAppendPage) batch.appendPageToMap(retained.rows.map(({ item }) => item)); };

  return {
    appendPageToMap, canAppendPage, captureRetained, displayRows: retained.rows, mapRoutes, standClusters, draft, setDraft, filters, page, setPage, pageSize, setPageSize,
    sort, toggleSort, busyRouteId: mapMutation.isPending ? mapMutation.variables?.route_id : null, data, loading, error, batch,
    allResultsChecked: filteredSelection.checked, toggleAllResults: filteredSelection.toggle,
    detectingAnomalies: detection.isPending || anomaliesQuery.isFetching,
    detectSelectedAnomalies, anomalousIdSet,
    savingReview: reviewMutation.isPending, batchSavingReview: batchReviewMutation.isPending,
    selectionBlocked: filteredSelection.blocked,
    addSelectedToMap: () => {
      const ids = getSelected();
      if (ids?.length) batch.addSelectedToMap(ids);
    },
    removeSelectedFromMap: () => {
      const ids = getSelected();
      if (ids?.length) batch.removeSelectedFromMap(ids);
    },
    totalAllStatuses,
    invalidateRoutes, toggleOnMap, filterSameOd, applyReview, applyBatchReview,
    applyFilters, applyImmediatePatch, resetFilters, openRouteFlights, copyRouteId,
  };
}
