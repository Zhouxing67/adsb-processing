import { shortcutHint } from '@/domain/shortcuts';
import type { RouteTableInspection } from '@/features/routes/useRouteTableInspection';
import { useMapEntries } from '@/features/map/useMapEntries';
import { formatRouteOd } from '@/domain/features';
import { useMemo } from 'react';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import type { MapRouteEntry } from '@/api/types';
import { mapActions } from '@/state/map/mapActions';
import { showError } from '@/state/notifications/useStatusStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { Prohibit as Ban, Check, Eye, Airplane as Plane, PushPin, X } from '@phosphor-icons/react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { InspectionStepper, MapRailFooter } from '@/components/ui/inspection-stepper';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton, RAIL_ACTION_REVEAL } from '@/components/ui/workbench-shell';
import { ROUTE_COLORS as routeColors, ROUTE_STATUS_LABELS as routeStatusLabels } from '@/domain/palette';
import { FLOW_CORRIDOR_THRESHOLD } from '@/features/map/pathOverlay';
import { useRailInspection } from '@/features/map/useRailInspection';
import { cn } from '@/lib/utils';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';

interface MapRouteListProps {
  tableInspection: RouteTableInspection;
  splitView: boolean;
}

export function MapRouteList({ splitView, tableInspection }: MapRouteListProps) {
  const { loadRoute } = useMapEntries();
  const sortedRoutes = useMemo<Array<[string, MapRouteEntry]>>(() => tableInspection.source === 'table'
    ? tableInspection.rows.map(({ item }, slot) => [item.route_id, tableInspection.entries.get(item.route_id) ?? {
      label: formatRouteOd(item), slot, visible: true, geometry: { route: item, path: { type: 'FeatureCollection', features: [] } },
    }]) : [...tableInspection.entries].sort((a, b) => a[1].slot - b[1].slot), [tableInspection]);
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
  const comparisonRouteId = useRouteInspectionStore(store => store.comparisonRouteId);
  const comparisonCount = useRouteComparison().trajectories.size;
  const routesLayer = useMapLayerStore(store => store.routesLayer);
  const isolatedKey = tableInspection.showAllPage ? null : tableInspection.currentRouteId;
  const pin = async (routeId: string, label: string) => {
    try {
      const value = await loadRoute({ route_id: routeId, label });
      if (!useMapLayerStore.getState().routesLayer.entries.has(routeId)) mapActions.setRoute({ routeId, value });
    } catch (error) { showError(error instanceof Error ? error.message : '路径加载失败'); }
  };
  const handleIsolateRoute = (routeId: string | null) => {
    if (routeId) tableInspection.select(routeId); else tableInspection.showAll();
  };
  const reviewRoute = (routeId: string, status: 'verified' | 'rejected') => tableInspection.review(routeId, status);
  const inspection = useRailInspection({
    sortedEntries: sortedRoutes,
    isolatedKey,
    highlighted: routesLayer.highlighted,
  });

  return (
    <>
      <InspectionStepper
        total={sortedRoutes.length}
        currentIndex={inspection.currentIndex}
        onPrev={() => tableInspection.step(-1)}
        onNext={() => tableInspection.step(1)}
        showAllHint={shortcutHint('all')}
        showAllShortcut="Esc"
        onShowAll={tableInspection.showAll}
      />
      {tableInspection?.error && <Button size="sm" variant="outline" onClick={tableInspection.retry}>重新加载路径</Button>}
      <ScrollArea className="min-h-0 flex-1 bg-background/60">
        <div className="divide-y divide-border/60 px-2 py-1">
          {sortedRoutes.length === 0 && (
            <Empty className="py-12">
              <EmptyDescription>尚无地图展示路径</EmptyDescription>
            </Empty>
          )}
          {sortedRoutes.map(([routeId, entry]) => {
            const isolated = isolatedKey === routeId;
            const highlighted = inspection.flashingKey === routeId;
            const slotColor = routeColors[entry.slot % routeColors.length];
            const route = entry.geometry.route;
            const activeComparisonCount = comparisonRouteId === routeId ? comparisonCount : 0;
            const denseMode = sortedRoutes.length >= FLOW_CORRIDOR_THRESHOLD;
            const useNeutralBadge = denseMode && !isolated && !highlighted;
            const statusDotClass =
              route.status === 'verified' || route.status === 'manual'
                ? 'bg-status-success'
                : route.status === 'rejected'
                  ? 'bg-status-danger'
                  : 'bg-muted-foreground/45';
            return (
              <div
                key={routeId}
                data-route-id={routeId}
                data-current={isolated}
                ref={element => inspection.setItemRef(routeId, element)}
                data-highlighted={highlighted ? 'true' : undefined}
                className={cn(
                  'group relative flex flex-col gap-1.5 rounded-md px-2 py-2 transition-colors hover:bg-background',
                  isolated && 'bg-background ring-1 ring-inset ring-primary/30 shadow-2xs',
                  highlighted && 'bg-primary/5 ring-2 ring-inset ring-primary/45',
                )}
                onMouseEnter={() => useMapLayerStore.getState().setHoveredTarget({ kind: 'route', key: routeId })}
                onMouseLeave={() => {
                  const current = useMapLayerStore.getState().hoveredTarget;
                  if (current?.kind === 'route' && current.key === routeId) {
                    useMapLayerStore.getState().setHoveredTarget(null);
                  }
                }}
              >
                <div className="flex min-w-0 items-center gap-2">
                  <span
                    aria-hidden="true"
                    className={cn(
                      'grid h-5 w-5 shrink-0 place-items-center rounded-sm border font-mono text-[11px] font-semibold leading-none tabular-nums transition-colors',
                      useNeutralBadge
                        ? 'border-border bg-background text-muted-foreground group-hover:border-primary group-hover:text-primary'
                        : isolated || highlighted
                          ? 'border-primary bg-primary/10 text-primary'
                          : 'bg-background',
                    )}
                    style={
                      useNeutralBadge || isolated || highlighted
                        ? undefined
                        : { borderColor: slotColor, color: slotColor }
                    }
                  >
                    {entry.slot + 1}
                  </span>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Button
                        variant="ghost"
                        size="xs"
                        className="h-auto min-w-0 flex-1 justify-start px-0 py-0 font-mono text-xs font-medium text-foreground hover:bg-transparent hover:text-primary"
                        aria-label={`${entry.slot + 1} ${entry.label}`}
                        onClick={() => {
                          if (tableInspection.currentRouteId === routeId) tableInspection.focus(routeId);
                          tableInspection.select(routeId);
                        }}
                      >
                        <span className="truncate">{entry.label}</span>
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent side="right" className="font-mono text-[11px]">
                      定位路径
                    </TooltipContent>
                  </Tooltip>
                  {activeComparisonCount > 0 && (
                    <Badge
                      variant="secondary"
                      className="h-4 shrink-0 px-1 text-[11px] font-normal text-primary tabular-nums"
                      title={shortcutHint('compare')}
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
                      label={tableInspection.source === 'table' ? `${routesLayer.entries.has(routeId) ? '已加入地图' : '加入地图'} ${entry.label}` : `移除路径 ${entry.label}`}
                      tooltip={tableInspection.source === 'table' ? routesLayer.entries.has(routeId) ? '已加入地图' : shortcutHint('pin') : '移出地图'}
                      disabled={tableInspection.source === 'table' && routesLayer.entries.has(routeId)}
                      onClick={() => tableInspection.source === 'table' ? void pin(routeId, entry.label) : mapActions.setRoute({ routeId, value: null })}
                    >
                      {tableInspection.source === 'table' ? <PushPin className="h-3 w-3" /> : <X className="h-3 w-3" />}
                    </IconActionButton>
                  </div>
                </div>
                <div className="flex items-center justify-between gap-1 pl-7 text-[11px] text-muted-foreground">
                  <span className="flex min-w-0 items-center gap-1.5 truncate font-mono tabular-nums">
                    <span className="inline-flex shrink-0 items-center gap-1 font-sans text-foreground/85">
                      <span aria-hidden="true" className={cn('h-1.5 w-1.5 rounded-full', statusDotClass)} />
                      {routeStatusLabels[route.status] ?? route.status}
                    </span>
                    <span className="truncate">
                      {Math.round(route.total_length_m)} m
                    </span>
                    <span>{route.flight_count ?? 0} 架次</span>
                  </span>
                  <div className="flex shrink-0 items-center gap-0.5">
                    <IconActionButton
                      size="icon-xs"
                      variant={route.status === 'verified' ? 'secondary' : 'ghost'}
                      reveal={route.status === 'verified' || isolated ? undefined : 'rail'}
                      disabled={tableInspection.savingReview}
                      className={cn(
                        'h-5 w-5 [&_svg]:size-3',
                        route.status === 'verified'
                          ? 'text-accent-teal'
                          : 'hover:text-accent-teal',
                      )}
                      label={`通过路径 ${entry.label}`}
                      tooltip={shortcutHint('verify')}
                      onClick={() => void reviewRoute(routeId, 'verified')}
                    >
                      <Check />
                    </IconActionButton>
                    <IconActionButton
                      size="icon-xs"
                      variant={route.status === 'rejected' ? 'secondary' : 'ghost'}
                      reveal={route.status === 'rejected' || isolated ? undefined : 'rail'}
                      disabled={tableInspection.savingReview}
                      className={cn(
                        'h-5 w-5 [&_svg]:size-3',
                        route.status === 'rejected'
                          ? 'text-destructive'
                          : 'hover:text-destructive',
                      )}
                      label={`拒绝路径 ${entry.label}`}
                      tooltip={shortcutHint('reject')}
                      onClick={() => void reviewRoute(routeId, 'rejected')}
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
                        tooltip={shortcutHint('related')}
                        onClick={() => routeInspectionActions.inspectFlights(routeId)}
                      >
                        <Plane />
                      </IconActionButton>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </ScrollArea>

      {tableInspection.source === 'table' ? <div className="flex justify-between border-t border-border p-2">
        <Button size="sm" variant="outline" disabled={tableInspection.loading || tableInspection.page <= 1} onClick={() => tableInspection.changePage(-1)}>上一页</Button>
        <Button size="sm" variant="outline" disabled={tableInspection.loading || tableInspection.page >= tableInspection.totalPages} onClick={() => tableInspection.changePage(1)}>下一页</Button>
      </div> : <MapRailFooter
        disabled={!routesLayer.entries.size}
        fitLabel="适配全部路径"
        clearLabel="清空地图路径"
        onFitAll={() => mapActions.fitRoutes({ preserveView: splitView })}
        onClear={() => mapActions.clearRoutes()}
      />}
    </>
  );
}
