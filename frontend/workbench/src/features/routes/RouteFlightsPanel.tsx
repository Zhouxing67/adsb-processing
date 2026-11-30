import { useState } from 'react';
import { Crosshair, FileText, Layers, MapPinOff, MapPinPlus, RefreshCw, Route, X } from 'lucide-react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { FlightItem, RouteItem } from '@/api/types';
import { useWorkbench } from '@/app/WorkbenchContext';
import type { MapFlightInput, MapRouteInput } from '@/app/WorkbenchContext';
import { useMapLayerStore } from '@/app/useMapLayerStore';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Spinner } from '@/components/ui/spinner';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { formatRouteOd } from '@/domain/features';
import { ROUTE_STATUS_LABELS as routeStatusLabels } from '@/domain/palette';
import { cn } from '@/lib/utils';
import { routeQueryKeys } from './routeQueries';

const QUICK_OVERLAY_LIMIT = 5;

interface RouteFlightsPanelProps {
  routeId: string;
  splitView: boolean;
  onOpenDetail(flightKey: string): Promise<void>;
  onEnsureOverlay(): void;
  onClose(): void;
}

export function RouteFlightsPanel({
  routeId,
  splitView,
  onOpenDetail,
  onEnsureOverlay,
  onClose,
}: RouteFlightsPanelProps) {
  const wb = useWorkbench();
  const mapFlights = useMapLayerStore(store => store.flightsLayer.entries);
  const mapRoutes = useMapLayerStore(store => store.routesLayer.entries);
  const queryClient = useQueryClient();
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [batchLoading, setBatchLoading] = useState(false);

  const flightsQuery = useQuery({
    queryKey: routeQueryKeys.flights(routeId),
    queryFn: ({ signal }) => api.routeFlights(routeId, 50, signal),
  });

  const data = flightsQuery.data ?? null;
  const route = data?.route ?? null;
  const items = data?.items ?? [];
  const loading = flightsQuery.isFetching;
  const error = flightsQuery.error instanceof Error ? flightsQuery.error.message : '';

  const ensureRouteOnMap = async (target: RouteItem, focus = false) => {
    if (!target.matches_current_graph) return false;
    if (!useMapLayerStore.getState().routesLayer.entries.has(target.route_id)) {
      const geometry = await api.routeGeometry(target.route_id);
      const entry: MapRouteInput = {
        geometry,
        label: formatRouteOd(target),
        visible: true,
      };
      wb.dispatch({ type: 'map-route', routeId: target.route_id, value: entry });
    }
    if (focus) {
      wb.dispatch({ type: 'focus-route', routeId: target.route_id, preserveView: splitView });
    }
    return true;
  };

  const handleToggleFlight = async (item: FlightItem) => {
    if (useMapLayerStore.getState().flightsLayer.entries.has(item.flight_key)) {
      wb.dispatch({ type: 'map-flight', key: item.flight_key, value: null });
      return;
    }
    setBusyKey(item.flight_key);
    try {
      if (route) await ensureRouteOnMap(route, false);
      const geometry = await api.geometry(item.flight_key);
      wb.dispatch({
        type: 'map-flight',
        key: item.flight_key,
        value: {
          geometry,
          label: item.flight_id || geometry.flight_id,
          trajectoryVisible: true,
          pathVisible: false,
        },
      });
      onEnsureOverlay();
      wb.dispatch({ type: 'focus-flight', key: item.flight_key, preserveView: splitView });
    } catch (failure) {
      wb.dispatch({ type: 'error', value: failure instanceof Error ? failure.message : '航班轨迹加载失败' });
    } finally {
      setBusyKey(current => (current === item.flight_key ? null : current));
    }
  };

  const handleOverlaySample = async () => {
    if (!route || items.length === 0) return;
    setBatchLoading(true);
    try {
      await ensureRouteOnMap(route, false);
      const sample = items.slice(0, QUICK_OVERLAY_LIMIT);
      const existing = useMapLayerStore.getState().flightsLayer.entries;
      const pending = sample.filter(item => !existing.has(item.flight_key));
      const loaded = await Promise.all(
        pending.map(async (item): Promise<{ key: string; value: MapFlightInput }> => {
          const geometry = await api.geometry(item.flight_key);
          return {
            key: item.flight_key,
            value: {
              geometry,
              label: item.flight_id || geometry.flight_id,
              trajectoryVisible: true,
              pathVisible: false,
            },
          };
        }),
      );
      if (loaded.length > 0) {
        wb.dispatch({ type: 'map-flights-batch', entries: loaded });
      }
      onEnsureOverlay();
      if (route.matches_current_graph) {
        wb.dispatch({ type: 'focus-route', routeId: route.route_id, preserveView: splitView });
      }
      wb.dispatch({
        type: 'status',
        value: `已叠加 ${sample.length} 架次支撑航班轨迹对照路径 ${formatRouteOd(route)}`,
      });
    } catch (failure) {
      wb.dispatch({ type: 'error', value: failure instanceof Error ? failure.message : '批量叠加轨迹失败' });
    } finally {
      setBatchLoading(false);
    }
  };

  const onMapKeys = items.filter(item => mapFlights.has(item.flight_key)).map(item => item.flight_key);
  const routeOnMap = route ? mapRoutes.has(route.route_id) : false;

  const handleRemoveOverlaid = () => {
    for (const key of onMapKeys) {
      wb.dispatch({ type: 'map-flight', key, value: null });
    }
    if (onMapKeys.length > 0) {
      wb.dispatch({ type: 'status', value: `已移出 ${onMapKeys.length} 条支撑航班轨迹` });
    }
  };

  return (
    <aside className="relative flex h-full min-h-0 w-full flex-col bg-muted">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <div className="min-w-0">
          <h2 className="m-0 truncate text-[15px] leading-tight font-semibold text-foreground">支撑航班</h2>
          {route && (
            <p className="m-0 mt-0.5 truncate text-[11px] leading-tight text-muted-foreground" title={route.route_id}>
              {formatRouteOd(route)}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-0.5">
          <IconActionButton
            variant="ghost"
            size="icon-xs"
            label="刷新支撑航班"
            tooltip="刷新支撑航班"
            disabled={loading}
            onClick={() => void queryClient.invalidateQueries({ queryKey: routeQueryKeys.flights(routeId) })}
          >
            <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
          </IconActionButton>
          <Button variant="ghost" size="icon-xs" aria-label="关闭支撑航班" onClick={onClose}>
            <X className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {route && (
        <div className="shrink-0 space-y-2.5 border-b border-border bg-background/70 px-4 py-3 text-xs">
          <div className="grid grid-cols-3 gap-1.5 tabular-nums">
            <div className="rounded-md border border-border/70 bg-background px-2 py-1.5">
              <strong className="block text-sm leading-tight font-semibold text-foreground">
                {Math.round(route.total_length_m)} m
              </strong>
              <span className="mt-0.5 block text-[11px] text-muted-foreground">路径长度</span>
            </div>
            <div className="rounded-md border border-border/70 bg-background px-2 py-1.5">
              <strong className="block text-sm leading-tight font-semibold text-foreground">
                {route.edge_count}
              </strong>
              <span className="mt-0.5 block text-[11px] text-muted-foreground">边数</span>
            </div>
            <div className="rounded-md border border-border/70 bg-background px-2 py-1.5">
              <strong className="block text-sm leading-tight font-semibold text-primary">
                {data?.total ?? 0}
              </strong>
              <span className="mt-0.5 block text-[11px] text-muted-foreground">支撑架次</span>
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                variant="default"
                size="xs"
                className="h-7 gap-1 px-2 text-xs"
                disabled={batchLoading || items.length === 0}
                onClick={() => void handleOverlaySample()}
              >
                {batchLoading ? <Spinner className="h-3 w-3" /> : <Layers className="h-3.5 w-3.5" />}
                <span>
                  {items.length <= QUICK_OVERLAY_LIMIT
                    ? `叠加全部（${items.length}）`
                    : `叠加前 ${QUICK_OVERLAY_LIMIT} 条轨迹`}
                </span>
              </Button>
              {route.matches_current_graph && (
                <Button
                  variant="outline"
                  size="xs"
                  className="h-7 gap-1 px-2 text-xs"
                  disabled={batchLoading}
                  onClick={() => void ensureRouteOnMap(route, true)}
                >
                  <Route className="h-3.5 w-3.5" />
                  <span>{routeOnMap ? '定位路径' : '路径上地图'}</span>
                </Button>
              )}
              {onMapKeys.length > 0 && (
                <Button
                  variant="ghost"
                  size="xs"
                  className="h-7 px-2 text-xs text-muted-foreground hover:text-foreground"
                  onClick={handleRemoveOverlaid}
                >
                  移出已叠（{onMapKeys.length}）
                </Button>
              )}
            </div>
            <Badge variant="secondary" className="h-5 px-1.5 text-[11px] font-normal">
              {routeStatusLabels[route.status] ?? route.status}
            </Badge>
          </div>
        </div>
      )}

      <ScrollArea className="min-h-0 flex-1 bg-background/60">
        {loading && !data ? (
          <div className="grid place-items-center py-12">
            <Spinner className="h-5 w-5" />
          </div>
        ) : error ? (
          <div className="p-4 text-xs text-destructive">{error}</div>
        ) : items.length === 0 ? (
          <Empty className="py-12">
            <EmptyDescription>该路径暂无关联的支撑航班记录</EmptyDescription>
          </Empty>
        ) : (
          <div className="divide-y divide-border/60 px-2 py-1">
            {items.map(item => {
              const onMap = mapFlights.has(item.flight_key);
              const isIssue = wb.issuesLoaded ? wb.issueKeys.has(item.flight_key) : Boolean(item.is_issue);
              const busy = busyKey === item.flight_key || batchLoading;
              return (
                <div
                  key={item.flight_key}
                  className={cn(
                    'group flex flex-col gap-1 rounded-md px-2 py-2 transition-colors hover:bg-background',
                    onMap && 'bg-background shadow-2xs',
                  )}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <strong className="truncate text-xs font-medium text-foreground">
                            {item.flight_number || item.flight_id}
                          </strong>
                        </TooltipTrigger>
                        <TooltipContent side="left" className="font-mono text-[11px]">
                          {item.flight_id}
                        </TooltipContent>
                      </Tooltip>
                      {isIssue && (
                        <Badge
                          variant="destructive"
                          className="h-4 px-1 text-[11px]"
                          title={item.issue_reason || '已归档到 match_issues'}
                        >
                          异常
                        </Badge>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-0.5">
                      <IconActionButton
                        size="icon-xs"
                        variant={onMap ? 'secondary' : 'ghost'}
                        disabled={busy}
                        label={onMap ? '移出地图' : '叠加原始轨迹'}
                        tooltip={onMap ? '移出地图' : '叠加原始轨迹'}
                        onClick={() => void handleToggleFlight(item)}
                      >
                        {onMap ? <MapPinOff className="h-3 w-3" /> : <MapPinPlus className="h-3 w-3" />}
                      </IconActionButton>
                      {onMap && (
                        <IconActionButton
                          size="icon-xs"
                          reveal="rail"
                          label="在地图中定位"
                          tooltip="在地图中定位"
                          onClick={() => wb.dispatch({ type: 'focus-flight', key: item.flight_key, preserveView: splitView })}
                        >
                          <Crosshair className="h-3 w-3" />
                        </IconActionButton>
                      )}
                      <IconActionButton
                        size="icon-xs"
                        reveal="rail"
                        label="查看观测记录"
                        tooltip="查看观测记录"
                        onClick={() => void onOpenDetail(item.flight_key)}
                      >
                        <FileText className="h-3 w-3" />
                      </IconActionButton>
                    </div>
                  </div>
                  <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground tabular-nums">
                    <span className="truncate">{item.start_time.replace('T', ' ').slice(5, 16)}</span>
                    <span className="shrink-0">
                      {item.stand_position || '空机位'} · {item.point_count} 点
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </ScrollArea>

      {data && data.total > items.length && (
        <div className="shrink-0 border-t border-border bg-background px-4 py-2 text-[11px] text-muted-foreground tabular-nums">
          仅展示最近 {items.length} / 共 {data.total} 架次
        </div>
      )}
    </aside>
  );
}
