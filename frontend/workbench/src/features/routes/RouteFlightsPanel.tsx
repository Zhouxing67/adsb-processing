import { useRouteWorkspaceInspection } from './RouteWorkspace';
import { useEffect, useRef, useState } from 'react';
import { Eye, EyeSlash, PushPin } from '@phosphor-icons/react';
import { showError } from '@/state/notifications/useStatusStore';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import { shortcutHint } from '@/domain/shortcuts';
import type { FlightItem, RouteItem } from '@/api/types';
import { useMatchIssues } from '@/api/useWorkbenchQueries';
import { useMapEntries } from '@/features/map/useMapEntries';
import { mapActions } from '@/state/map/mapActions';
import { showStatus } from '@/state/notifications/useStatusStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { FileText, Stack as Layers, ArrowsClockwise as RefreshCw, Path as Route, X } from '@phosphor-icons/react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { Label } from '@/components/ui/label';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Spinner } from '@/components/ui/spinner';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { formatRouteOd } from '@/domain/features';
import { FLIGHT_COLORS as colors, ROUTE_STATUS_LABELS as routeStatusLabels } from '@/domain/palette';
import { cn } from '@/lib/utils';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { routeFlightsOptions, routeQueryKeys } from '@/api/routeQueries';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import { ROUTE_COMPARISON_LIMIT, useRouteComparisonOverlay } from './useRouteComparisonOverlay';

interface RouteFlightsPanelProps {
  routeId: string;
  splitView: boolean;
  onOpenDetail(flightKey: string): Promise<void>;
  onClose(): void;
}

export function RouteFlightsPanel({
  routeId,
  splitView,
  onOpenDetail,
  onClose,
}: RouteFlightsPanelProps) {
  const inspection = useRouteWorkspaceInspection();
  const { issueKeys, issuesLoaded } = useMatchIssues();
  const mapRoutes = useMapLayerStore(store => store.routesLayer.entries);
  const comparisonRouteId = useRouteInspectionStore(store => store.comparisonRouteId);
  const { trajectories: comparisonTrajectories, flightKeys: comparisonFlightKeys, pendingFlightKeys } = useRouteComparison();
  const autoOverlayOnStep = useRouteInspectionStore(store => store.autoOverlayOnStep);
  const queryClient = useQueryClient();
  const selectedKey = useRouteInspectionStore(store => store.selectedComparisonKey);
  const selectedRow = useRef<HTMLDivElement>(null);
  const [pinning, setPinning] = useState<string | null>(null);
  const mapFlights = useMapLayerStore(store => store.flightsLayer.entries);
  useEffect(() => { selectedRow.current?.scrollIntoView({ block: 'nearest' }); }, [selectedKey]);
  const { loadFlight, ensureRoute } = useMapEntries(routeId);
  const {
    loadingRouteId,
    toggleTopFlights,
    toggleSingleFlight,
  } = useRouteComparisonOverlay();

  const flightsQuery = useQuery(routeFlightsOptions(routeId));

  const data = flightsQuery.data ?? null;
  const route = data?.route ?? null;
  const items = data?.items ?? [];
  const loading = flightsQuery.isFetching;
  const error = flightsQuery.error instanceof Error ? flightsQuery.error.message : '';
  const batchLoading = loadingRouteId === routeId;

  const isCurrentComparison = comparisonRouteId === routeId;
  const overlaidCount = isCurrentComparison ? comparisonTrajectories.size : 0;
  const routeOnMap = route ? mapRoutes.has(route.route_id) : false;

  const ensureRouteOnMap = async (target: RouteItem, focus = false) => {
    if (focus && inspection?.keys.includes(target.route_id)) {
      inspection.select(target.route_id);
      inspection.focus(target.route_id);
      return true;
    }
    const ready = await ensureRoute({ ...target, label: formatRouteOd(target) });
    if (ready && focus) mapActions.focusRoute({ routeId: target.route_id, preserveView: splitView });
    return ready;
  };

  const handleOverlayTop = async () => {
    if (!route || items.length === 0) return;
    await toggleTopFlights(routeId);
  };

  const selectFlight = async (item: FlightItem) => {
    routeInspectionActions.selectComparisonFlight(item.flight_key);
    if (!comparisonFlightKeys.includes(item.flight_key)) await toggleSingleFlight(routeId, item);
  };
  const pinFlight = async (item: FlightItem) => {
    setPinning(item.flight_key);
    try {
      const value = await loadFlight({ ...item, label: String(item.flight_number || item.flight_id) });
      if (!useMapLayerStore.getState().flightsLayer.entries.has(item.flight_key)) mapActions.setFlight({ key: item.flight_key, value });
    } catch (error) { showError(error instanceof Error ? error.message : String(error)); }
    finally { setPinning(null); }
  };
  const handleToggleFlight = async (item: FlightItem) => {
    await toggleSingleFlight(routeId, item);
  };

  useKeyboardShortcuts([
    shortcut('compare', () => void handleOverlayTop(), !batchLoading && items.length > 0),
    shortcut('related', onClose),
  ], { scope: 'inspection', contexts: ['route-flights'] });

  const handleClearComparison = () => {
    if (overlaidCount === 0) return;
    routeInspectionActions.clearComparison();
    showStatus(`已清除 ${overlaidCount} 条路径比对轨迹`);
  };

  return (
    <aside data-shortcut-context="route-flights" className="relative flex h-full min-h-0 w-full flex-col bg-background">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border bg-background px-4">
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
          <IconActionButton variant="ghost" size="icon-xs" label="关闭支撑航班" onClick={onClose}>
            <X className="h-4 w-4" />
          </IconActionButton>
        </div>
      </div>

      {route && (
        <div className="shrink-0 space-y-2.5 border-b border-border bg-muted/40 px-4 py-3 text-xs">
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
                variant={overlaidCount > 0 ? 'secondary' : 'default'}
                size="xs"
                className="h-7 gap-1 px-2 text-xs"
                disabled={batchLoading || items.length === 0}
                title={shortcutHint('compare')}
                onClick={() => void handleOverlayTop()}
              >
                {batchLoading ? <Spinner className="h-3 w-3" /> : <Layers className="h-3.5 w-3.5" />}
                <span>
                  {overlaidCount > 0
                    ? `清除比对（${overlaidCount}）`
                    : items.length <= ROUTE_COMPARISON_LIMIT
                      ? `比对全部（${items.length}）`
                      : `比对最近 ${ROUTE_COMPARISON_LIMIT} 条`}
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
                  <span>{inspection?.keys.includes(route.route_id) || routeOnMap ? '定位路径' : '路径上地图'}</span>
                </Button>
              )}
            </div>
            <Badge variant="secondary" className="h-5 px-1.5 text-[11px] font-normal">
              {routeStatusLabels[route.status] ?? route.status}
            </Badge>
          </div>

          <div className="flex items-center justify-between gap-2 pt-0.5">
            <Label
              className="flex cursor-pointer items-center gap-1.5 text-[11px] font-normal text-muted-foreground hover:text-foreground"
              title="切换路径时自动叠加比对轨迹"
            >
              <Checkbox
                checked={autoOverlayOnStep}
                onCheckedChange={checked => routeInspectionActions.setAutoOverlayOnStep(checked === true)}
              />
              <span>巡检叠加最近 {ROUTE_COMPARISON_LIMIT} 条</span>
            </Label>
            {overlaidCount > 0 && (
              <Button
                variant="ghost"
                size="xs"
                className="h-5 px-1.5 text-[11px] text-muted-foreground hover:text-foreground"
                onClick={handleClearComparison}
              >
                清除
              </Button>
            )}
          </div>
        </div>
      )}

      <ScrollArea className="min-h-0 flex-1 bg-background">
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
              const comparisonEntry = isCurrentComparison ? comparisonTrajectories.get(item.flight_key) : undefined;
              const desiredSlot = isCurrentComparison ? comparisonFlightKeys.indexOf(item.flight_key) : undefined;
              const pending = isCurrentComparison && pendingFlightKeys.has(item.flight_key) && !comparisonEntry;
              const overlaid = Boolean(comparisonEntry) || pending;
              const isIssue = issuesLoaded ? issueKeys.has(item.flight_key) : Boolean(item.is_issue);
              const slotColor = desiredSlot !== undefined && desiredSlot >= 0 ? colors[desiredSlot % colors.length] : undefined;
              return (
                <div
                  key={item.flight_key}
                  ref={selectedKey === item.flight_key ? selectedRow : undefined}
                  data-selected={selectedKey === item.flight_key}
                  onClick={event => {
                    if (!(event.target as HTMLElement).closest('button')) void selectFlight(item);
                  }}
                  onMouseEnter={() => useMapLayerStore.getState().setHoveredTarget({ kind: 'flight', key: item.flight_key })}
                  onMouseLeave={() => useMapLayerStore.getState().setHoveredTarget(null)}
                  className={cn(
                    'group relative flex cursor-pointer flex-col gap-1 rounded-md py-2 pr-2 transition-colors hover:bg-muted/50',
                    overlaid ? 'bg-muted/40 pl-3.5' : 'pl-2',
                    selectedKey === item.flight_key && 'ring-1 ring-inset ring-primary bg-primary/5',
                  )}
                >
                  {slotColor && (
                    <span
                      aria-hidden="true"
                      className="absolute bottom-2 left-1 top-2 w-[3px] rounded-full"
                      style={{ backgroundColor: slotColor }}
                    />
                  )}
                  <div className="flex items-center justify-between gap-1.5">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button variant="ghost" size="xs" className="h-auto truncate px-0 text-xs font-medium" onClick={() => void selectFlight(item)}>
                            {item.flight_number || item.flight_id}
                          </Button>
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
                        variant={overlaid ? 'secondary' : 'ghost'}
                        disabled={batchLoading}
                        label={overlaid ? '取消比对' : '参与比对'}
                        tooltip={pending ? '加载中（点击取消叠加）' : overlaid ? '取消比对' : '参与比对'}
                        onClick={() => void handleToggleFlight(item)}
                      >
                        {pending ? (
                          <Spinner className="h-3 w-3" />
                        ) : overlaid ? (
                          <Eye className="h-3 w-3" />
                        ) : (
                          <EyeSlash className="h-3 w-3" />
                        )}
                      </IconActionButton>
                      <IconActionButton size="icon-xs" label={mapFlights.has(item.flight_key) ? '已加入地图' : '加入地图'} disabled={mapFlights.has(item.flight_key) || pinning === item.flight_key} onClick={() => void pinFlight(item)}>
                        {pinning === item.flight_key ? <Spinner className="h-3 w-3" /> : <PushPin className="h-3 w-3" />}
                      </IconActionButton>
                      <IconActionButton
                        size="icon-xs"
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
                      {item.stand_position ? `机位 ${item.stand_position}` : '空机位'}，{item.point_count} 个观测点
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
