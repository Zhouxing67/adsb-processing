import type { RouteLoadTarget } from '@/features/map/mapEntries';
import type { RouteItem } from '@/api/types';
import { useMapEntries } from '@/features/map/useMapEntries';
import { mapActions } from '@/state/map/mapActions';
import { showStatus } from '@/state/notifications/useStatusStore';
import { useCallback, useEffect, useMemo, useState } from 'react';

import { useMapBatchLoader } from '@/features/map/useMapBatchLoader';
import type { MapRouteInput } from '@/state/map/useMapLayerStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';

interface UseRouteBatchSelectionOptions {
  items: RouteItem[];
  page: number;
  pageScope: string;
  totalPages: number;
  splitView: boolean;
  labelFor(item: RouteItem): string;
  onCommitPage(pageNumber: number): void;
  fetchPage(targetPage: number, signal: AbortSignal): Promise<{ items: RouteItem[]; page: number }>;
}

export function useRouteBatchSelection({
  items,
  page,
  pageScope,
  totalPages,
  splitView,
  labelFor,
  onCommitPage,
  fetchPage,
}: UseRouteBatchSelectionOptions) {

  const { loadRoute, loadRoutesBatch } = useMapEntries();
  const mapRoutes = useMapLayerStore(store => store.routesLayer.entries);
  const [selectedRouteIds, setSelectedRouteIds] = useState<Set<string>>(() => new Set());

  const mapLoader = useMapBatchLoader<RouteLoadTarget, MapRouteInput>({
    kind: 'routes',
    pageScope,
    unitLabel: '路径',
    page,
    totalPages,
    getKey: item => item.route_id,
    fetchEntry: loadRoute,
    fetchBatch: loadRoutesBatch,
    batchSize: 500,
    onCommitAdd: entries => {
      mapActions.addRoutes({ entries: entries.map(({ key, value }) => ({ routeId: key, value })) });
      mapActions.fitRoutes({ preserveView: splitView });
    },
    onCommitReplace: entries => {
      mapActions.replaceRoutes({ entries: entries.map(({ key, value }) => ({ routeId: key, value })), isolateFirst: true, preserveView: splitView });
    },
    onCommitPage,
    fetchPage: async (targetPage, signal) => {
      const result = await fetchPage(targetPage, signal);
      return {
        items: result.items
          .filter(item => item.matches_current_graph)
          .map(item => ({ route_id: item.route_id, label: labelFor(item) })),
        page: result.page,
      };
    },
  });

  useEffect(() => {
    if (items.length === 0) return;
    setSelectedRouteIds(current => {
      if (current.size === 0) return current;
      let changed = false;
      const next = new Set(current);
      for (const item of items) {
        if (!item.matches_current_graph && next.has(item.route_id)) {
          next.delete(item.route_id);
          changed = true;
        }
      }
      return changed ? next : current;
    });
  }, [items]);

  const selectablePageItems = useMemo(
    () => items.filter(item => item.matches_current_graph),
    [items],
  );

  const allPageSelected = useMemo(
    () =>
      selectablePageItems.length > 0 &&
      selectablePageItems.every(item => selectedRouteIds.has(item.route_id)),
    [selectablePageItems, selectedRouteIds],
  );

  const selectedOnMapCount = useMemo(() => {
    let count = 0;
    selectedRouteIds.forEach(routeId => {
      if (mapRoutes.has(routeId)) count += 1;
    });
    return count;
  }, [selectedRouteIds, mapRoutes]);

  const toggleSelectRoute = useCallback((item: RouteItem, checked: boolean) => {
    if (!item.matches_current_graph) return;
    setSelectedRouteIds(current => {
      const next = new Set(current);
      if (checked) next.add(item.route_id);
      else next.delete(item.route_id);
      return next;
    });
  }, []);

  const toggleSelectPage = useCallback(() => {
    if (selectablePageItems.length === 0) return;
    setSelectedRouteIds(current => {
      const next = new Set(current);
      if (allPageSelected) {
        selectablePageItems.forEach(item => next.delete(item.route_id));
      } else {
        selectablePageItems.forEach(item => next.add(item.route_id));
      }
      return next;
    });
  }, [selectablePageItems, allPageSelected]);

  const mergeSelectedIds = useCallback((routeIds: string[]) => {
    setSelectedRouteIds(current => {
      const next = new Set(current);
      routeIds.forEach(id => next.add(id));
      return next;
    });
  }, []);

  const removeSelectedIds = useCallback((routeIds: string[]) => {
    setSelectedRouteIds(current => {
      const next = new Set(current);
      routeIds.forEach(id => next.delete(id));
      return next;
    });
  }, []);

  const clearSelection = useCallback(() => setSelectedRouteIds(new Set()), []);

  const addRouteItemsToMap = useCallback(
    (targetItems: RouteItem[]) => {
      const validItems = targetItems.filter(item => item.matches_current_graph);
      if (validItems.length === 0) return;
      const pending = validItems
        .filter(item => !mapRoutes.has(item.route_id))
        .map(item => ({ route_id: item.route_id, label: labelFor(item) }));
      if (pending.length === 0) {
        mapActions.fitRoutes({ preserveView: splitView });
        showStatus(`所选 ${validItems.length} 条路径均已在地图中`);
        return;
      }
      mapLoader.addItems(pending);
    },
    [splitView, mapLoader, mapRoutes, labelFor],
  );

  const addSelectedToMap = useCallback((targetIds = [...selectedRouteIds]) => {
    if (targetIds.length === 0) return;
    const itemById = new Map(items.map(item => [item.route_id, item]));
    const pending: RouteLoadTarget[] = [];
    targetIds.forEach(routeId => {
      if (mapRoutes.has(routeId)) return;
      const known = itemById.get(routeId);
      pending.push({ route_id: routeId, label: known ? labelFor(known) : undefined });
    });
    if (pending.length === 0) {
      mapActions.fitRoutes({ preserveView: splitView });
      showStatus(`所选 ${targetIds.length} 条路径均已在地图中`);
      return;
    }
    mapLoader.addItems(pending);
  }, [selectedRouteIds, items, mapRoutes, labelFor, splitView, mapLoader]);

  const replaceItemsOnMap = useCallback(
    (targetItems: RouteItem[], pageNumber?: number) =>
      mapLoader.replaceItems(
        targetItems
          .filter(item => item.matches_current_graph)
          .map(item => ({ route_id: item.route_id, label: labelFor(item) })),
        pageNumber,
      ),
    [mapLoader, labelFor],
  );

  const removeSelectedFromMap = useCallback((targetIds = [...selectedRouteIds]) => {
    const onMapIds = targetIds.filter(routeId => mapRoutes.has(routeId));
    if (onMapIds.length === 0) return;
    mapActions.removeRoutes({ routeIds: onMapIds });
    showStatus(`已从地图移出 ${onMapIds.length} 条路径`);
  }, [selectedRouteIds, mapRoutes]);

  return {
    selectedRouteIds,
    addingProgress: mapLoader.addingProgress,
    confirmDialog: mapLoader.confirmDialog,
    dismissConfirm: mapLoader.dismissConfirm,
    selectablePageItems,
    allPageSelected,
    selectedOnMapCount,
    toggleSelectRoute,
    toggleSelectPage,
    mergeSelectedIds,
    removeSelectedIds,
    clearSelection,
    addSelectedToMap,
    addRouteItemsToMap,
    replaceItemsOnMap,
    removeSelectedFromMap,
    cancelAddToMap: mapLoader.cancel,
  };
}
