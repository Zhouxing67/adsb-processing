import { routeQueryKeys } from '@/api/routeQueries';
import type { MapRouteEntry, RouteGeometry } from '@/api/types';
import { useQueryClient } from '@tanstack/react-query';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useNavigationStore } from '@/state/workbench/useNavigationStore';
import { Prohibit as Ban, Check, Crosshair, Eye, Airplane as Plane, X } from '@phosphor-icons/react';
import { useRef } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { InspectionStepper, MapRailFooter } from '@/components/ui/inspection-stepper';
import { KeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton, RAIL_ACTION_REVEAL } from '@/components/ui/workbench-shell';
import { ROUTE_COLORS as routeColors, ROUTE_STATUS_LABELS as routeStatusLabels } from '@/domain/palette';
import { useRailInspection } from '@/features/map/useRailInspection';
import { useRouteComparisonOverlay } from '@/features/routes/useRouteComparisonOverlay';
import { useUpdateRouteReview } from '@/features/routes/useRouteReviewMutations';
import { copyToClipboard } from '@/lib/clipboard';
import { cn } from '@/lib/utils';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';

interface MapRouteListProps {
  sortedRoutes: Array<[string, MapRouteEntry]>;
  splitView: boolean;
}

export function MapRouteList({ sortedRoutes, splitView }: MapRouteListProps) {
  const queryClient = useQueryClient();
  const currentView = useNavigationStore(store => store.view);
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
  const comparisonRouteId = useRouteInspectionStore(store => store.comparisonRouteId);
  const comparisonCount = useRouteInspectionStore(store => store.comparisonTrajectories.size);
  const routesLayer = useMapLayerStore(store => store.routesLayer);
  const { overlayTopFlights, toggleTopFlights, cancel: cancelComparison } = useRouteComparisonOverlay();
  const reviewMutation = useUpdateRouteReview();
  const stepNextRef = useRef<() => void>(() => {});

  const handleIsolateRoute = (routeId: string | null) => {
    cancelComparison();
    mapActions.isolateRoute({ routeId });
    const { inspectedRouteId: openRouteId, autoOverlayOnStep } = useRouteInspectionStore.getState();
    if (routeId !== null) {
      if (openRouteId !== null && openRouteId !== routeId) {
        routeInspectionActions.inspectFlights(routeId);
      }
      if (autoOverlayOnStep) {
        void overlayTopFlights(routeId, { silentIfEmpty: true });
      }
    }
  };

  const reviewRoute = async (routeId: string, status: 'verified' | 'rejected', advanceAfter = false) => {
    if (reviewMutation.isPending) return;
    const entry = useMapLayerStore.getState().routesLayer.entries.get(routeId);
    if (!entry) return;
    const routeGeometry = queryClient.getQueryData<RouteGeometry>(routeQueryKeys.geometry(routeId));
    try {
      const updated = await reviewMutation.mutateAsync({
        routeId,
        status,
        note: routeGeometry?.route.note ?? null,
      });
      const statusLabel = routeStatusLabels[updated.status] ?? updated.status;
      const currentIdx = sortedRoutes.findIndex(([key]) => key === routeId);
      const hasNext = currentIdx >= 0 && currentIdx < sortedRoutes.length - 1;
      if (advanceAfter && hasNext) {
        stepNextRef.current();
        showStatus(`已将 ${entry.label} 设为「${statusLabel}」，已切换下一条`);
      } else if (advanceAfter && currentIdx === sortedRoutes.length - 1 && sortedRoutes.length > 0) {
        showStatus(`已将 ${entry.label} 设为「${statusLabel}」（已是当前列表最后一条）`);
      } else {
        showStatus(`已将 ${entry.label} 设为「${statusLabel}」`);
      }
    } catch {
      // Error surfaced via useUpdateRouteReview
    }
  };

  const handleShortcutReview = (status: 'verified' | 'rejected') => {
    const activeRouteId = routesLayer.isolatedKey;
    if (!activeRouteId) {
      if (sortedRoutes.length > 0) {
        showStatus('请先单选路径');
      }
      return;
    }
    void reviewRoute(activeRouteId, status, true);
  };

  const handleToggleTopComparison = () => {
    const activeRouteId = routesLayer.isolatedKey;
    if (!activeRouteId) {
      if (sortedRoutes.length > 0) {
        showStatus('请先单选路径');
      }
      return;
    }
    void toggleTopFlights(activeRouteId);
  };

  const handleToggleFlightsPanel = () => {
    const activeRouteId = routesLayer.isolatedKey;
    if (!activeRouteId) {
      if (sortedRoutes.length > 0) {
        showStatus('请先单选路径');
      }
      return;
    }
    routeInspectionActions.inspectFlights(inspectedRouteId === activeRouteId ? null : activeRouteId);
  };

  const inspection = useRailInspection({
    kind: 'routes',
    sortedEntries: sortedRoutes,
    isolatedKey: routesLayer.isolatedKey,
    highlighted: routesLayer.highlighted,
    onIsolate: handleIsolateRoute,
    onFocus: routeId => mapActions.focusRoute({ routeId, preserveView: splitView }),
    onFitAll: () => mapActions.fitRoutes({ preserveView: splitView }),
    extraBindings: [
      {
        key: 'v',
        label: '审校通过并跳下一条',
        category: '路径巡检',
        onTrigger: () => handleShortcutReview('verified'),
      },
      {
        key: 'r',
        label: '审校驳回并跳下一条',
        category: '路径巡检',
        onTrigger: () => handleShortcutReview('rejected'),
      },
      {
        key: 't',
        label: '叠加/清除前 5 条比对轨迹',
        category: '路径巡检',
        onTrigger: handleToggleTopComparison,
      },
      {
        key: 'f',
        label: '切换支撑航班面板',
        category: '路径巡检',
        onTrigger: handleToggleFlightsPanel,
      },
    ],
  });
  stepNextRef.current = () => inspection.step(1);

  return (
    <>
      <KeyboardShortcuts
        scope="inspection"
        enabled={
          (splitView || currentView === 'map') &&
          routesLayer.visible &&
          sortedRoutes.length > 0
        }
        bindings={inspection.bindings}
      />
      <InspectionStepper
        total={sortedRoutes.length}
        currentIndex={inspection.currentIndex}
        onPrev={() => inspection.step(-1)}
        onNext={() => inspection.step(1)}
        onShowAll={inspection.showAll}
      />
      <ScrollArea className="min-h-0 flex-1 bg-background/60">
        <div className="divide-y divide-border/60 px-2 py-1">
          {sortedRoutes.length === 0 && (
            <Empty className="py-12">
              <EmptyDescription>尚无地图展示路径</EmptyDescription>
            </Empty>
          )}
          {sortedRoutes.map(([routeId, entry]) => {
            const isolated = routesLayer.isolatedKey === routeId;
            const highlighted = inspection.flashingKey === routeId;
            const slotColor = routeColors[entry.slot % routeColors.length];
            const route = entry.geometry.route;
            const activeComparisonCount = comparisonRouteId === routeId ? comparisonCount : 0;
            return (
              <div
                key={routeId}
                ref={element => inspection.setItemRef(routeId, element)}
                data-highlighted={highlighted ? 'true' : undefined}
                className={cn(
                  'group relative flex flex-col gap-1 rounded-md py-1.5 pl-3 pr-1.5 transition-all hover:bg-background',
                  isolated && 'bg-background shadow-2xs',
                  highlighted && 'bg-accent/80 ring-2 ring-primary/45',
                )}
              >
                <span
                  aria-hidden="true"
                  className="absolute bottom-1.5 left-1 top-1.5 w-[3px] rounded-full"
                  style={{ backgroundColor: slotColor }}
                />
                <div className="flex min-w-0 items-center gap-1.5">
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Button
                        variant="ghost"
                        size="xs"
                        className="h-auto min-w-0 flex-1 justify-start px-0 py-0 text-xs font-medium text-foreground hover:bg-transparent hover:text-primary"
                        onClick={() => {
                          void copyToClipboard(routeId).then(
                            () => showStatus(`已复制路径 ID：${routeId}`),
                            () => showError('复制失败，请手动复制'),
                          );
                        }}
                      >
                        <span className="truncate">{entry.label}</span>
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent side="right" className="font-mono text-[11px]">
                      点击复制 {routeId}
                    </TooltipContent>
                  </Tooltip>
                  {activeComparisonCount > 0 && (
                    <Badge
                      variant="secondary"
                      className="h-4 shrink-0 px-1 text-[11px] font-normal text-primary tabular-nums"
                      title="比对轨迹 (T)"
                    >
                      {activeComparisonCount} 轨
                    </Badge>
                  )}
                  <div className="flex shrink-0 items-center gap-0.5">
                    <IconActionButton
                      variant="ghost"
                      size="icon-xs"
                      className={cn(
                        'h-5 w-5',
                        isolated
                          ? 'bg-primary text-primary-foreground opacity-100 hover:bg-primary/90 hover:text-primary-foreground'
                          : RAIL_ACTION_REVEAL,
                      )}
                      label={isolated ? '恢复全部路径' : `仅显示 ${entry.label}`}
                      aria-pressed={isolated}
                      tooltip={isolated ? '恢复全部地图路径' : '仅显示此路径'}
                      onClick={() => handleIsolateRoute(isolated ? null : routeId)}
                    >
                      <Eye className="h-3 w-3" />
                    </IconActionButton>
                    <IconActionButton
                      variant="ghost"
                      size="icon-xs"
                      className={cn('h-5 w-5', RAIL_ACTION_REVEAL, 'hover:text-destructive')}
                      label={`移除路径 ${entry.label}`}
                      tooltip="移出地图"
                      onClick={() => mapActions.setRoute({ routeId, value: null })}
                    >
                      <X className="h-3 w-3" />
                    </IconActionButton>
                  </div>
                </div>
                <div className="flex items-center justify-between gap-1 text-[11px] text-muted-foreground">
                  <span className="truncate tabular-nums">
                    {Math.round(route.total_length_m)} m · {route.flight_count ?? 0} 架次 ·{' '}
                    <span
                      className={cn(
                        (route.status === 'verified' || route.status === 'manual') && 'text-accent-teal',
                        route.status === 'rejected' && 'text-destructive',
                      )}
                    >
                      {routeStatusLabels[route.status] ?? route.status}
                    </span>
                  </span>
                  <div className="flex shrink-0 items-center gap-0.5">
                    <IconActionButton
                      size="icon-xs"
                      variant={route.status === 'verified' ? 'secondary' : 'ghost'}
                      reveal={route.status === 'verified' || isolated ? undefined : 'rail'}
                      disabled={reviewMutation.isPending}
                      className={cn(
                        'h-5 w-5 [&_svg]:size-3',
                        route.status === 'verified'
                          ? 'text-accent-teal'
                          : 'hover:text-accent-teal',
                      )}
                      label={`通过路径 ${entry.label}`}
                      tooltip="通过 (V)"
                      onClick={() => void reviewRoute(routeId, 'verified', false)}
                    >
                      <Check />
                    </IconActionButton>
                    <IconActionButton
                      size="icon-xs"
                      variant={route.status === 'rejected' ? 'secondary' : 'ghost'}
                      reveal={route.status === 'rejected' || isolated ? undefined : 'rail'}
                      disabled={reviewMutation.isPending}
                      className={cn(
                        'h-5 w-5 [&_svg]:size-3',
                        route.status === 'rejected'
                          ? 'text-destructive'
                          : 'hover:text-destructive',
                      )}
                      label={`驳回路径 ${entry.label}`}
                      tooltip="驳回 (R)"
                      onClick={() => void reviewRoute(routeId, 'rejected', false)}
                    >
                      <Ban />
                    </IconActionButton>
                    {(route.flight_count ?? 0) > 0 && (
                      <IconActionButton
                        size="icon-xs"
                        variant={inspectedRouteId === routeId ? 'secondary' : 'ghost'}
                        reveal={inspectedRouteId === routeId ? undefined : 'rail'}
                        className="h-5 w-5 [&_svg]:size-3"
                        label="支撑航班"
                        tooltip={`查看 ${route.flight_count} 架次支撑航班并叠加比对轨迹（F）`}
                        onClick={() => routeInspectionActions.inspectFlights(routeId)}
                      >
                        <Plane />
                      </IconActionButton>
                    )}
                    <IconActionButton
                      size="icon-xs"
                      reveal="rail"
                      className="h-5 w-5 [&_svg]:size-3"
                      label="定位"
                      tooltip="在地图中定位"
                      onClick={() => mapActions.focusRoute({ routeId, preserveView: splitView })}
                    >
                      <Crosshair />
                    </IconActionButton>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </ScrollArea>

      <MapRailFooter
        disabled={!routesLayer.entries.size}
        fitLabel="适配全部路径"
        clearLabel="清空地图路径"
        onFitAll={() => mapActions.fitRoutes({ preserveView: splitView })}
        onClear={() => mapActions.clearRoutes()}
      />
    </>
  );
}
