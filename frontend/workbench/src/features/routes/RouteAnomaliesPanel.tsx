import { api } from '@/api/client';
import type { RouteAnomalyItem, RouteAnomalyResult } from '@/api/types';
import { MapBatchConfirmDialog } from '@/features/map/MapBatchConfirmDialog';
import { isAborted } from '@/features/map/mapEntries';
import { useMapBatchLoader } from '@/features/map/useMapBatchLoader';
import { useMapEntries } from '@/features/map/useMapEntries';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { routeInspectionActions } from '@/state/routes/useRouteInspectionStore';
import { useQueryClient } from '@tanstack/react-query';
import { Ban, Crosshair, MapPinPlus, ShieldAlert, X } from 'lucide-react';
import { useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Spinner } from '@/components/ui/spinner';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { formatRouteOd } from '@/domain/features';
import { ROUTE_ANOMALY_LABELS, ROUTE_STATUS_LABELS as statusLabels } from '@/domain/palette';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { routeQueryKeys } from './routeQueries';

interface RouteAnomaliesPanelProps {
  result: RouteAnomalyResult;
  splitView: boolean;
  onClose(): void;
}

export function RouteAnomaliesPanel({ result, splitView, onClose }: RouteAnomaliesPanelProps) {

  const queryClient = useQueryClient();
  const [rejecting, setRejecting] = useState(false);
  const { loadRoute, ensureRoute } = useMapEntries();
  const [focusingId, setFocusingId] = useState<string | null>(null);

  const rejectableIds = result.items
    .filter(item => item.status !== 'rejected')
    .map(item => item.route_id);

  const focusRouteOnMap = async (item: RouteAnomalyItem) => {
    const existing = useMapLayerStore.getState().routesLayer.entries.get(item.route_id);
    if (existing) {
      mapActions.focusRoute({ routeId: item.route_id, preserveView: splitView });
      return;
    }
    setFocusingId(item.route_id);
    try {
      await ensureRoute({ route_id: item.route_id, label: formatRouteOd(item) });
      mapActions.focusRoute({ routeId: item.route_id, preserveView: splitView });
    } catch (failure) {
      if (!isAborted(failure)) showError(failure instanceof Error ? failure.message : '路径几何加载失败');
    } finally {
      setFocusingId(current => (current === item.route_id ? null : current));
    }
  };

  const mapLoader = useMapBatchLoader({
    unitLabel: '异常路径', getKey: (item: RouteAnomalyItem) => item.route_id,
    fetchEntry: (item, signal) => loadRoute({ route_id: item.route_id, label: formatRouteOd(item) }, signal),
    onCommitAdd: entries => {
      mapActions.addRoutes({ entries: entries.map(({ key, value }) => ({ routeId: key, value })) });
      mapActions.fitRoutes({ preserveView: splitView });
    },
  });
  const addingAll = mapLoader.addingProgress !== null;
  const addAllToMap = () => {
    const existing = useMapLayerStore.getState().routesLayer.entries;
    const pending = result.items.filter(item => !existing.has(item.route_id));
    if (!pending.length) {
      mapActions.fitRoutes({ preserveView: splitView });
      showStatus(`当前 ${result.items.length} 条异常路径均已在地图中`);
      return;
    }
    mapLoader.addItems(pending);
  };

  const rejectAll = async () => {
    if (!rejectableIds.length) return;
    setRejecting(true);
    try {
      const summary = await api.batchUpdateRouteReview(rejectableIds, 'rejected', '异常检测驳回');
      const rejectedSet = new Set(summary.route_ids);
      routeInspectionActions.setAnomalies({ result: {
          ...result,
          items: result.items.map(item =>
            rejectedSet.has(item.route_id) ? { ...item, status: 'rejected' } : item,
          ),
        } });
      showStatus(`已批量驳回 ${summary.updated_count} 条异常路径`);
      await queryClient.invalidateQueries({ queryKey: routeQueryKeys.all });
    } catch (failure) {
      showError(failure instanceof Error ? failure.message : '批量驳回失败');
    } finally {
      setRejecting(false);
    }
  };

  return (
    <aside className="relative flex h-full min-h-0 w-full flex-col bg-background">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border bg-background px-4">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <ShieldAlert className="h-4 w-4 shrink-0 text-accent-amber" />
            <h2 className="m-0 truncate text-[15px] leading-tight font-semibold text-foreground">异常检测</h2>
          </div>
          <p className="m-0 mt-0.5 truncate text-[11px] leading-tight text-muted-foreground tabular-nums">
            已检测 {result.checked_count} 条，发现 {result.anomalous_count} 条异常
          </p>
        </div>
        <Button variant="ghost" size="icon-xs" aria-label="关闭异常检测" onClick={onClose}>
          <X className="h-4 w-4" />
        </Button>
      </div>

      {addingAll && <Button variant="ghost" size="sm" onClick={mapLoader.cancel}>取消加载</Button>}
      {result.anomalous_count > 0 && (
        <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-border bg-muted/40 px-4 py-2.5">
          <Button
            variant="outline"
            size="xs"
            className="h-7 gap-1 px-2 text-xs"
            disabled={addingAll}
            onClick={() => void addAllToMap()}
          >
            {addingAll ? <Spinner className="h-3 w-3" /> : <MapPinPlus className="h-3.5 w-3.5" />}
            <span>异常加入地图</span>
          </Button>
          <Button
            variant="destructive"
            size="xs"
            className="h-7 gap-1 px-2 text-xs"
            disabled={rejecting || rejectableIds.length === 0}
            onClick={() => void rejectAll()}
          >
            <Ban className="h-3.5 w-3.5" />
            <span>
              {rejectableIds.length === 0 ? '均已驳回' : `一键驳回（${rejectableIds.length}）`}
            </span>
          </Button>
        </div>
      )}

      <ScrollArea className="min-h-0 flex-1 bg-background">
        {result.items.length === 0 ? (
          <Empty className="py-12">
            <EmptyDescription>未发现明显异常路径</EmptyDescription>
          </Empty>
        ) : (
          <div className="divide-y divide-border/60 px-2 py-1">
            {result.items.map(item => (
              <div
                key={item.route_id}
                className="group flex flex-col gap-1 rounded-md px-2 py-2 transition-colors hover:bg-background"
              >
                <div className="flex items-center justify-between gap-1.5">
                  <strong className="truncate text-xs font-medium text-foreground" title={item.route_id}>
                    {formatRouteOd(item)}
                  </strong>
                  <IconActionButton
                    size="icon-xs"
                    reveal="rail"
                    disabled={focusingId === item.route_id}
                    label="在地图中定位"
                    tooltip="加载并在地图中定位"
                    onClick={() => void focusRouteOnMap(item)}
                  >
                    <Crosshair className="h-3 w-3" />
                  </IconActionButton>
                </div>
                <div className="flex items-center justify-between gap-1.5 text-[11px]">
                  <span className="text-muted-foreground tabular-nums">
                    {Math.round(item.total_length_m)} m / {item.flight_count} 架次
                  </span>
                  <div className="flex flex-wrap items-center gap-1">
                    {item.status === 'rejected' && (
                      <Badge variant="secondary" className="h-4 px-1 text-[11px] font-normal">
                        {statusLabels.rejected}
                      </Badge>
                    )}
                    {item.reasons.map(reason => (
                      <Tooltip key={reason.code}>
                        <TooltipTrigger asChild>
                          <Badge variant="warning" className="h-4 cursor-default px-1.5 text-[11px] font-normal">
                            {ROUTE_ANOMALY_LABELS[reason.code] ?? reason.code}
                          </Badge>
                        </TooltipTrigger>
                        <TooltipContent side="left" className="max-w-xs text-xs">
                          {reason.message}
                        </TooltipContent>
                      </Tooltip>
                    ))}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </ScrollArea>
      <MapBatchConfirmDialog dialog={mapLoader.confirmDialog} onClose={mapLoader.dismissConfirm} />
    </aside>
  );
}
