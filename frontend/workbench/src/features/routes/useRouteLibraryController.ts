import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, api } from '@/api/client';
import type { RouteItem, RouteList } from '@/api/types';
import { useWorkbench } from '@/app/WorkbenchContext';
import type { MapRouteInput } from '@/app/WorkbenchContext';
import { useMapLayerStore } from '@/app/useMapLayerStore';
import { cycleTableSort } from '@/components/ui/workbench-shell';
import type { TableSortState } from '@/components/ui/workbench-shell';
import { formatRouteOd } from '@/domain/features';
import { ROUTE_STATUS_LABELS as statusLabels } from '@/domain/palette';
import { copyToClipboard } from '@/lib/clipboard';
import { defaultRouteFilters } from './RouteFilterBar';
import type { RouteFilters } from './RouteFilterBar';
import { routeListParams, routeQueryKeys, routeSelectionParams } from './routeQueries';
import type { RouteSortColumn } from './routeQueries';
import { useRouteBatchSelection } from './useRouteBatchSelection';

export function useRouteLibraryController(active: boolean, splitView: boolean) {
  const wb = useWorkbench();
  const mapRoutes = useMapLayerStore(store => store.routesLayer.entries);
  const queryClient = useQueryClient();
  const standClusters = useMemo(() => wb.state?.stand_clusters ?? [], [wb.state?.stand_clusters]);
  const [draft, setDraft] = useState<RouteFilters>(defaultRouteFilters);
  const [filters, setFilters] = useState<RouteFilters>(defaultRouteFilters);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sort, setSort] = useState<TableSortState<RouteSortColumn>>({ sortBy: null, sortDir: 'desc' });
  const [busyRouteId, setBusyRouteId] = useState<string | null>(null);
  const [detectingAnomalies, setDetectingAnomalies] = useState(false);
  const [allResultsIntent, setAllResultsIntent] = useState<boolean | null>(null);
  const [filteredIds, setFilteredIds] = useState<{ data: RouteList; ids: string[] } | null>(null);
  const mountedRef = useRef(true);
  const toggleFilteredSeqRef = useRef(0);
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
  const pageError = routesQuery.error instanceof ApiError && routesQuery.error.detail?.context?.total_pages !== undefined;
  const error = routesQuery.error && !pageError
    ? routesQuery.error instanceof Error ? routesQuery.error.message : '路径库加载失败'
    : '';

  const invalidateRoutes = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: routeQueryKeys.all });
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

  useEffect(() => {
    if (!pageError || !(routesQuery.error instanceof ApiError)) return;
    setPage(Math.max(1, Number(routesQuery.error.detail?.context?.total_pages)));
  }, [pageError, routesQuery.error]);

  useEffect(() => {
    toggleFilteredSeqRef.current += 1;
    setAllResultsIntent(null);
  }, [filters, standClusters]);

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
      batch.clearSelection();
      const existingMapRoute = mapRoutes.get(updated.route_id);
      if (existingMapRoute) {
        wb.dispatch({
          type: 'map-route',
          routeId: updated.route_id,
          value: { ...existingMapRoute, geometry: { ...existingMapRoute.geometry, route: updated } },
        });
      }
      wb.dispatch({ type: 'status', value: `已更新路径状态为「${statusLabels[updated.status] ?? updated.status}」` });
      await invalidateRoutes();
    },
    onError: failure => {
      wb.dispatch({ type: 'error', value: failure instanceof Error ? failure.message : '路径审校更新失败' });
    },
  });

  const dispatch = wb.dispatch;
  const toggleAllResults = useCallback(async (checked: boolean) => {
    const seq = ++toggleFilteredSeqRef.current;
    setAllResultsIntent(checked);
    try {
      const result = await api.filteredRoutes(routeSelectionParams(filters, standClusters));
      if (seq !== toggleFilteredSeqRef.current || !mountedRef.current) return;
      if (data) setFilteredIds({ data, ids: result.route_ids });
      if (checked) batch.mergeSelectedIds(result.route_ids);
      else batch.removeSelectedIds(result.route_ids);
      dispatch({
        type: 'status',
        value: checked
          ? `已选择当前筛选的 ${result.count} 条路径`
          : `已取消当前筛选的 ${result.count} 条路径`,
      });
    } catch (failure) {
      if (seq === toggleFilteredSeqRef.current && mountedRef.current) {
        dispatch({ type: 'error', value: failure instanceof Error ? failure.message : '选择失败' });
      }
    } finally {
      if (seq === toggleFilteredSeqRef.current && mountedRef.current) {
        setAllResultsIntent(null);
      }
    }
  }, [filters, standClusters, data, batch, dispatch]);

  const allResultsSelected =
    batch.allPageSelected &&
    Boolean(data) &&
    (data!.total === batch.selectablePageItems.length ||
      (filteredIds?.data === data &&
        filteredIds.ids.length > 0 &&
        filteredIds.ids.every(id => batch.selectedRouteIds.has(id))));

  const detectSelectedAnomalies = useCallback(async () => {
    const routeIds = [...batch.selectedRouteIds];
    if (!routeIds.length) return;
    setDetectingAnomalies(true);
    try {
      const result = await api.detectRouteAnomalies({ route_ids: routeIds });
      if (!mountedRef.current) return;
      if (result.anomalous_count > 0) {
        dispatch({ type: 'set-route-anomalies', result, open: true });
        dispatch({
          type: 'status',
          value: `异常检测完成：${result.checked_count} 条中发现 ${result.anomalous_count} 条明显异常`,
        });
      } else {
        dispatch({ type: 'set-route-anomalies', result: null });
        dispatch({
          type: 'status',
          value: `异常检测完成：${result.checked_count} 条路径未发现明显异常`,
        });
      }
    } catch (failure) {
      if (mountedRef.current) {
        dispatch({ type: 'error', value: failure instanceof Error ? failure.message : '异常检测失败' });
      }
    } finally {
      if (mountedRef.current) setDetectingAnomalies(false);
    }
  }, [batch.selectedRouteIds, dispatch]);

  const toggleOnMap = useCallback(async (item: RouteItem, focus = false) => {
    if (useMapLayerStore.getState().routesLayer.entries.has(item.route_id)) {
      if (focus) dispatch({ type: 'focus-route', routeId: item.route_id, preserveView: splitView });
      else dispatch({ type: 'map-route', routeId: item.route_id, value: null });
      return;
    }
    if (!item.matches_current_graph) {
      dispatch({ type: 'error', value: '该路径属于历史机场图版本，无法在当前地图上渲染' });
      return;
    }
    setBusyRouteId(item.route_id);
    try {
      const geometry = await api.routeGeometry(item.route_id);
      if (!mountedRef.current) return;
      const entry: MapRouteInput = { geometry, label: formatRouteOd(item), visible: true };
      dispatch({ type: 'map-route', routeId: item.route_id, value: entry });
      if (focus) dispatch({ type: 'focus-route', routeId: item.route_id, preserveView: splitView });
      else dispatch({ type: 'status', value: `已将路径 ${entry.label} 加入地图` });
    } catch (failure) {
      if (mountedRef.current) {
        dispatch({ type: 'error', value: failure instanceof Error ? failure.message : '路径几何加载失败' });
      }
    } finally {
      if (mountedRef.current) setBusyRouteId(current => (current === item.route_id ? null : current));
    }
  }, [dispatch, splitView]);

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
    () => new Set((wb.routeAnomalyResult?.items ?? []).map(item => item.route_id)),
    [wb.routeAnomalyResult],
  );

  const toggleSort = useCallback((column: RouteSortColumn) => {
    setSort(current => cycleTableSort(current, column));
    setPage(1);
  }, []);

  const openRouteFlights = useCallback((routeId: string) => {
    dispatch({ type: 'inspect-route-flights', routeId });
  }, [dispatch]);

  const copyRouteId = useCallback((routeId: string) => {
    void copyToClipboard(routeId).then(
      () => dispatch({ type: 'status', value: `已复制路径 ID：${routeId}` }),
      () => dispatch({ type: 'error', value: '复制到剪贴板失败' }),
    );
  }, [dispatch]);

  return {
    wb, mapRoutes, standClusters, draft, setDraft, filters, page, setPage, pageSize, setPageSize,
    sort, toggleSort, busyRouteId, data, loading, error, batch,
    allResultsChecked: allResultsIntent ?? allResultsSelected, toggleAllResults,
    detectingAnomalies, detectSelectedAnomalies, anomalousIdSet,
    savingReview: reviewMutation.isPending, odCounts, totalAllStatuses,
    invalidateRoutes, toggleOnMap, overlaySameOd, applyReview,
    applyFilters, applyImmediatePatch, resetFilters, openRouteFlights, copyRouteId,
  };
}
