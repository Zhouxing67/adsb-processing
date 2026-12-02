import { api } from '@/api/client';
import type { RouteGeometry, RouteItem, RouteList } from '@/api/types';
import { useStandClusters } from '@/api/useWorkbenchQueries';
import { isAborted } from '@/features/map/mapEntries';
import { useMapEntries } from '@/features/map/useMapEntries';
import { useFilteredSelection } from '@/features/shared/useFilteredSelection';
import { usePageRecovery } from '@/features/shared/usePageRecovery';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type { TableSortState } from '@/components/ui/workbench-shell';
import { cycleTableSort } from '@/components/ui/workbench-shell';
import { formatRouteOd } from '@/domain/features';
import { ROUTE_STATUS_LABELS as statusLabels } from '@/domain/palette';
import { copyToClipboard } from '@/lib/clipboard';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import type { RouteFilters } from './RouteFilterBar';
import { defaultRouteFilters } from './RouteFilterBar';
import type { RouteSortColumn } from './routeQueries';
import { routeListParams, routeQueryKeys, routeSelectionParams } from './routeQueries';
import { useRouteBatchSelection } from './useRouteBatchSelection';

export function useRouteLibraryController(active: boolean, splitView: boolean) {
  const clusters = useStandClusters();
  const routeAnomalyResult = useRouteInspectionStore(store => store.routeAnomalyResult);
  const mapRoutes = useMapLayerStore(store => store.routesLayer.entries);
  const queryClient = useQueryClient();
  const { loadRoute } = useMapEntries();
  const standClusters = useMemo(() => clusters ?? [], [clusters]);
  const [draft, setDraft] = useState<RouteFilters>(defaultRouteFilters);
  const [filters, setFilters] = useState<RouteFilters>(defaultRouteFilters);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sort, setSort] = useState<TableSortState<RouteSortColumn>>({ sortBy: null, sortDir: 'desc' });
  const [busyRouteId, setBusyRouteId] = useState<string | null>(null);
  const [detectingAnomalies, setDetectingAnomalies] = useState(false);
  const mountedRef = useRef(true);
  const queryParams = useMemo(
    () => routeListParams(filters, standClusters, page, pageSize, sort),
    [filters, standClusters, page, pageSize, sort],
  );

  const routesQuery = useQuery({
    queryKey: routeQueryKeys.library(queryParams),
    queryFn: ({ signal }) => api.routes(queryParams, signal),
    enabled: active,
    placeholderData: keepPreviousData,
  });
  const data = routesQuery.data ?? null;
  const loading = routesQuery.isFetching;
  const pageError = usePageRecovery(routesQuery.error, setPage);
  const error = routesQuery.error && !pageError
    ? routesQuery.error instanceof Error ? routesQuery.error.message : '路径库加载失败'
    : '';

  const invalidateRoutes = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: routeQueryKeys.libraries() }),
      queryClient.invalidateQueries({ queryKey: routeQueryKeys.coverage() }),
      queryClient.invalidateQueries({ queryKey: routeQueryKeys.flightsAll() }),
    ]);
  }, [queryClient]);

  const batch = useRouteBatchSelection({
    items: data?.items ?? [],
    page,
    totalPages: data?.total_pages ?? 0,
    splitView,
    labelFor: formatRouteOd,
    fetchPage: async targetPage => {
      const targetParams = routeListParams(filters, standClusters, targetPage, pageSize, sort);
      const nextData = await queryClient.fetchQuery({
        queryKey: routeQueryKeys.library(targetParams),
        queryFn: ({ signal }) => api.routes(targetParams, signal),
      });
      if (mountedRef.current) setPage(nextData.page || targetPage);
      return { items: nextData.items, page: nextData.page || targetPage };
    },
  });

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const reviewMutation = useMutation({
    mutationFn: ({ routeId, status, note }: { routeId: string; status: string; note: string | null }) =>
      api.updateRouteReview(routeId, { status, note }),
    onSuccess: async updated => {
      queryClient.setQueriesData<RouteList>({ queryKey: routeQueryKeys.libraries() }, current => {
        if (!current) return current;
        const previous = current.items.find(item => item.route_id === updated.route_id);
        if (!previous) return current;
        const nextCounts = { ...current.status_counts };
        if (previous.status !== updated.status) {
          nextCounts[previous.status] = Math.max(0, (nextCounts[previous.status] ?? 0) - 1);
          nextCounts[updated.status] = (nextCounts[updated.status] ?? 0) + 1;
        }
        return {
          ...current,
          status_counts: nextCounts,
          items: current.items.map(item => (item.route_id === updated.route_id ? updated : item)),
        };
      });
      queryClient.setQueryData<RouteGeometry>(routeQueryKeys.geometry(updated.route_id), current =>
        current ? { ...current, route: updated } : current,
      );
      batch.clearSelection();
      const existingMapRoute = useMapLayerStore.getState().routesLayer.entries.get(updated.route_id);
      if (existingMapRoute) {
        mapActions.setRoute({ routeId: updated.route_id, value: { ...existingMapRoute, geometry: { ...existingMapRoute.geometry, route: updated } } });
      }
      showStatus(`已更新路径状态为「${statusLabels[updated.status] ?? updated.status}」`);
      await invalidateRoutes();
    },
    onError: failure => {
      showError(failure instanceof Error ? failure.message : '路径审校更新失败');
    },
  });


  const selectionParams = routeSelectionParams(filters, standClusters);
  const filteredSelection = useFilteredSelection({
    queryKey: routeQueryKeys.filteredSelection(selectionParams, routesQuery.dataUpdatedAt),
    fetchKeys: async signal => {
      const result = await api.filteredRoutes(selectionParams, signal);
      return { keys: result.route_ids, count: result.count };
    },
    selected: batch.selectedRouteIds, allPageSelected: batch.allPageSelected,
    pageCount: batch.selectablePageItems.length, total: data?.total ?? 0, unitLabel: '路径',
    merge: batch.mergeSelectedIds, remove: batch.removeSelectedIds, onError: showError,
  });

  const detectSelectedAnomalies = useCallback(async () => {
    const routeIds = [...batch.selectedRouteIds];
    if (!routeIds.length) return;
    setDetectingAnomalies(true);
    try {
      const result = await api.detectRouteAnomalies({ route_ids: routeIds });
      if (!mountedRef.current) return;
      if (result.anomalous_count > 0) {
        routeInspectionActions.setAnomalies({ result, open: true });
        showStatus(`异常检测完成：${result.checked_count} 条中发现 ${result.anomalous_count} 条明显异常`);
      } else {
        routeInspectionActions.setAnomalies({ result: null });
        showStatus(`异常检测完成：${result.checked_count} 条路径未发现明显异常`);
      }
    } catch (failure) {
      if (mountedRef.current) {
        showError(failure instanceof Error ? failure.message : '异常检测失败');
      }
    } finally {
      if (mountedRef.current) setDetectingAnomalies(false);
    }
  }, [batch.selectedRouteIds]);

  const toggleOnMap = useCallback(async (item: RouteItem, focus = false) => {
    if (useMapLayerStore.getState().routesLayer.entries.has(item.route_id)) {
      if (focus) mapActions.focusRoute({ routeId: item.route_id, preserveView: splitView });
      else mapActions.setRoute({ routeId: item.route_id, value: null });
      return;
    }
    if (!item.matches_current_graph) {
      showError('该路径属于历史机场图版本，无法在当前地图上渲染');
      return;
    }
    setBusyRouteId(item.route_id);
    try {
      const entry = await loadRoute({ route_id: item.route_id, label: formatRouteOd(item), matches_current_graph: item.matches_current_graph });
      if (!mountedRef.current) return;
      mapActions.setRoute({ routeId: item.route_id, value: entry });
      if (focus) mapActions.focusRoute({ routeId: item.route_id, preserveView: splitView });
      else showStatus(`已将路径 ${entry.label} 加入地图`);
    } catch (failure) {
      if (mountedRef.current && !isAborted(failure)) {
        showError(failure instanceof Error ? failure.message : '路径几何加载失败');
      }
    } finally {
      if (mountedRef.current) setBusyRouteId(current => (current === item.route_id ? null : current));
    }
  }, [splitView, loadRoute]);

  const addRouteItemsToMap = batch.addRouteItemsToMap;
  const overlaySameOd = useCallback((item: RouteItem) => {
    if (!data) return;
    const peers = data.items.filter(
      candidate =>
        candidate.matches_current_graph &&
        candidate.movement === item.movement &&
        candidate.stand_ref === item.stand_ref &&
        candidate.runway_ref === item.runway_ref,
    );
    addRouteItemsToMap(peers);
  }, [data, addRouteItemsToMap]);

  const mutateReviewAsync = reviewMutation.mutateAsync;
  const applyReview = useCallback(async (routeId: string, status: string, note: string | null): Promise<boolean> => {
    try {
      await mutateReviewAsync({ routeId, status, note });
      return true;
    } catch {
      return false;
    }
  }, [mutateReviewAsync]);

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

  const odCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of data?.items ?? []) {
      const key = `${item.movement}\0${item.stand_ref}\0${item.runway_ref ?? ''}`;
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return counts;
  }, [data]);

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
  }, []);

  const openRouteFlights = useCallback((routeId: string) => {
    routeInspectionActions.inspectFlights(routeId);
  }, []);

  const copyRouteId = useCallback((routeId: string) => {
    void copyToClipboard(routeId).then(
      () => showStatus(`已复制路径 ID：${routeId}`),
      () => showError('复制到剪贴板失败'),
    );
  }, []);

  return {
    mapRoutes, standClusters, draft, setDraft, filters, page, setPage, pageSize, setPageSize,
    sort, toggleSort, busyRouteId, data, loading, error, batch,
    allResultsChecked: filteredSelection.checked, toggleAllResults: filteredSelection.toggle,
    detectingAnomalies, detectSelectedAnomalies, anomalousIdSet,
    savingReview: reviewMutation.isPending, odCounts, totalAllStatuses,
    invalidateRoutes, toggleOnMap, overlaySameOd, applyReview,
    applyFilters, applyImmediatePatch, resetFilters, openRouteFlights, copyRouteId,
  };
}
