import { shortcut } from '@/features/shared/inspectionShortcuts';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { shortcutHint } from '@/domain/shortcuts';
import type { RouteTableInspection } from '@/features/routes/useRouteTableInspection';
import { useMapEntries } from '@/features/map/useMapEntries';
import { formatRouteOd } from '@/domain/features';
import { useEffect, useMemo, useRef } from 'react';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import { routeQueryKeys } from '@/api/routeQueries';
import type { MapRouteEntry, RouteGeometry } from '@/api/types';
import { useQueryClient } from '@tanstack/react-query';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useNavigationStore } from '@/state/workbench/useNavigationStore';
import { Prohibit as Ban, Check, Eye, Airplane as Plane, PushPin, X } from '@phosphor-icons/react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { InspectionStepper, MapRailFooter } from '@/components/ui/inspection-stepper';
import { KeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton, RAIL_ACTION_REVEAL } from '@/components/ui/workbench-shell';
import { ROUTE_COLORS as routeColors, ROUTE_STATUS_LABELS as routeStatusLabels } from '@/domain/palette';
import { FLOW_CORRIDOR_THRESHOLD } from '@/features/map/pathOverlay';
import { useRailInspection } from '@/features/map/useRailInspection';
import { useRouteComparisonOverlay } from '@/features/routes/useRouteComparisonOverlay';
import { useUpdateRouteReview } from '@/features/routes/useRouteReviewMutations';
import { copyToClipboard } from '@/lib/clipboard';
import { cn } from '@/lib/utils';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';

interface MapRouteListProps {
  tableInspection?: RouteTableInspection;
  sortedRoutes: Array<[string, MapRouteEntry]>;
  splitView: boolean;
}

export function MapRouteList({ sortedRoutes: manualRoutes, splitView, tableInspection }: MapRouteListProps) {
  const inspectingFlights = useFlightInspectionStore(store => store.active);
  const inspectingRoutes = useRouteTableInspectionStore(store => store.active);
  const { loadRoute } = useMapEntries();
  const sortedRoutes = useMemo<Array<[string, MapRouteEntry]>>(() => tableInspection
    ? tableInspection.rows.map(({ item }, slot) => [item.route_id, tableInspection.entries.get(item.route_id) ?? {
      label: formatRouteOd(item), slot, visible: true, geometry: { route: item, path: { type: 'FeatureCollection', features: [] } },
    }]) : manualRoutes, [tableInspection, manualRoutes]);
  const queryClient = useQueryClient();
  const currentView = useNavigationStore(store => store.view);
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
  const comparisonRouteId = useRouteInspectionStore(store => store.comparisonRouteId);
  const comparisonCount = useRouteComparison().trajectories.size;
  const routesLayer = useMapLayerStore(store => store.routesLayer);
  const { overlayTopFlights, toggleTopFlights } = useRouteComparisonOverlay();
  const reviewMutation = useUpdateRouteReview();
  const reviewing = useRef(false);
  const lifetime = useRef(0);
  useEffect(() => {
    const revision = lifetime.current + 1;
    lifetime.current = revision;
    return () => { lifetime.current = revision + 1; };
  }, [inspectingFlights, inspectingRoutes]);

  const isolatedKey = tableInspection ? tableInspection.showAllPage ? null : tableInspection.currentRouteId : routesLayer.isolatedKey;
  const pin = async (routeId: string, label: string) => {
    try {
      const value = await loadRoute({ route_id: routeId, label });
      if (!useMapLayerStore.getState().routesLayer.entries.has(routeId)) mapActions.setRoute({ routeId, value });
    } catch (error) { showError(error instanceof Error ? error.message : '路径加载失败'); }
  };
  const handleIsolateRoute = (routeId: string | null) => {
    if (tableInspection) {
      if (routeId) tableInspection.select(routeId); else tableInspection.showAll();
      return;
    }
    mapActions.isolateRoute({ routeId });
    const { inspectedRouteId: openRouteId, autoOverlayOnStep } = useRouteInspectionStore.getState();
    if (routeId !== null) {
      if (openRouteId !== null && openRouteId !== routeId) {
        routeInspectionActions.inspectFlights(routeId);
      }
      if (autoOverlayOnStep) {
        void overlayTopFlights(routeId);
      }
    }
  };

  const reviewRoute = async (routeId: string, status: 'verified' | 'rejected'): Promise<boolean> => {
    if (tableInspection) return tableInspection.review(routeId, status);
    if (reviewMutation.isPending || reviewing.current) return false;
    const entry = useMapLayerStore.getState().routesLayer.entries.get(routeId);
    if (!entry) return false;
    reviewing.current = true;
    const routeGeometry = queryClient.getQueryData<RouteGeometry>(routeQueryKeys.geometry(routeId));
    try {
      const updated = await reviewMutation.mutateAsync({
        routeId,
        status,
        note: routeGeometry?.route.note ?? null,
      });
      const statusLabel = routeStatusLabels[updated.status] ?? updated.status;
      showStatus(`已将 ${entry.label} 设为「${statusLabel}」`);
      return true;
    } catch {
      return false;
    } finally { reviewing.current = false; }
  };

  const handleShortcutReview = (status: 'verified' | 'rejected') => {
    const activeRouteId = isolatedKey;
    if (!activeRouteId) {
      if (sortedRoutes.length > 0) {
        showStatus('请先单选路径');
      }
      return;
    }
    void reviewRoute(activeRouteId, status);
  };

  const reviewAndNext = async (status: 'verified' | 'rejected') => {
    if (!isolatedKey) return;
    const key = isolatedKey;
    const next = sortedRoutes[sortedRoutes.findIndex(([id]) => id === key) + 1]?.[0];
    const before = useMapLayerStore.getState().routesLayer;
    const revision = lifetime.current;
    if (!await reviewRoute(key, status) || !next) return;
    const current = useMapLayerStore.getState().routesLayer;
    if (current !== before || lifetime.current !== revision || current.isolatedKey !== key
      || useRouteTableInspectionStore.getState().active || useFlightInspectionStore.getState().active) return;
    handleIsolateRoute(next);
    mapActions.focusRoute({ routeId: next, preserveView: splitView });
  };

  const handleToggleTopComparison = () => {
    const activeRouteId = isolatedKey;
    if (!activeRouteId) {
      if (sortedRoutes.length > 0) {
        showStatus('请先单选路径');
      }
      return;
    }
    void toggleTopFlights(activeRouteId);
  };

  const handleToggleFlightsPanel = () => {
    const activeRouteId = isolatedKey;
    if (!activeRouteId) {
      if (sortedRoutes.length > 0) {
        showStatus('请先单选路径');
      }
      return;
    }
    routeInspectionActions.inspectFlights(inspectedRouteId === activeRouteId ? null : activeRouteId);
  };

  const inspection = useRailInspection({
    sortedEntries: sortedRoutes,
    isolatedKey,
    highlighted: routesLayer.highlighted,
    onIsolate: handleIsolateRoute,
    onFocus: routeId => { if (!tableInspection) mapActions.focusRoute({ routeId, preserveView: splitView }); },
    onFitAll: () => { if (!tableInspection) mapActions.fitRoutes({ preserveView: splitView }); },
    extraBindings: [
      shortcut('verify', () => handleShortcutReview('verified'), !reviewMutation.isPending),
      shortcut('reject', () => handleShortcutReview('rejected'), !reviewMutation.isPending),
      shortcut('verifyNext', () => void reviewAndNext('verified'), !reviewMutation.isPending),
      shortcut('rejectNext', () => void reviewAndNext('rejected'), !reviewMutation.isPending),
      shortcut('compare', handleToggleTopComparison), shortcut('related', handleToggleFlightsPanel),
    ],
  });

  return (
    <>
      <KeyboardShortcuts
        scope="inspection"
        enabled={
          !tableInspection && !inspectingFlights && !inspectingRoutes && (splitView || currentView === 'map') &&
          (Boolean(tableInspection) || (routesLayer.visible && sortedRoutes.length > 0))
        }
        contexts={['map']}
        bindings={inspection.bindings}
      />
      <InspectionStepper
        total={sortedRoutes.length}
        currentIndex={inspection.currentIndex}
        onPrev={() => inspection.step(-1)}
        onNext={() => inspection.step(1)}
        showAllHint={shortcutHint('all')}
        showAllShortcut={tableInspection ? null : 'Esc'}
        onShowAll={inspection.showAll}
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
                        aria-label={tableInspection ? `${entry.slot + 1} ${entry.label}` : undefined}
                        onClick={() => {
                          if (tableInspection) {
                            if (tableInspection.currentRouteId === routeId) tableInspection.focus(routeId);
                            tableInspection.select(routeId);
                            return;
                          }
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
                      {tableInspection ? '定位路径' : `复制 ${routeId}`}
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
                      label={tableInspection ? `${routesLayer.entries.has(routeId) ? '已加入地图' : '加入地图'} ${entry.label}` : `移除路径 ${entry.label}`}
                      tooltip={tableInspection ? routesLayer.entries.has(routeId) ? '已加入地图' : shortcutHint('pin') : '移出地图'}
                      disabled={Boolean(tableInspection) && routesLayer.entries.has(routeId)}
                      onClick={() => tableInspection ? void pin(routeId, entry.label) : mapActions.setRoute({ routeId, value: null })}
                    >
                      {tableInspection ? <PushPin className="h-3 w-3" /> : <X className="h-3 w-3" />}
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
                      disabled={tableInspection?.savingReview ?? reviewMutation.isPending}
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
                      disabled={tableInspection?.savingReview ?? reviewMutation.isPending}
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

      {tableInspection ? <div className="flex justify-between border-t border-border p-2">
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
