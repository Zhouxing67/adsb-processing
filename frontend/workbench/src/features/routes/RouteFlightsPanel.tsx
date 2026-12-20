import { formatFlightLabel } from '@/domain/features';
import { ControlGroup, MetricGrid, PanelSection } from '@/components/ui/control-layout';
import { StatusBadge } from '@/components/ui/status-badge';
import { routeStatusPresentation } from '@/domain/statusPresentation';
import type { RouteTableInspection } from './useRouteTableInspection';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type MutableRefObject } from 'react';
import { Eye, EyeSlash, PushPin } from '@phosphor-icons/react';
import { showError } from '@/state/notifications/useStatusStore';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import { shortcutHint } from '@/domain/shortcuts';
import type { FlightItem, RouteItem } from '@/api/types';
import { useMapEntries } from '@/features/map/useMapEntries';
import { mapActions } from '@/state/map/mapActions';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { FileText, Stack as Layers, ArrowsClockwise as RefreshCw, Path as Route, ArrowLeft, CaretLeft, CaretRight } from '@phosphor-icons/react';

import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { Label } from '@/components/ui/label';
import { Spinner } from '@/components/ui/spinner';
import { IconActionButton, ViewHeader, DataTableContainer, PaginationFooter, TablePagination,
  cycleTableSort, type TableSortState } from '@/components/ui/workbench-shell';
import { Table, TableBody, TableHeader, TableRow, TableHead, TableActionHead,
  TableActionCell, TableActions } from '@/components/ui/table';
import { FlightCatalogueSortHead, FlightIdentifierCell, FlightObservationCountCell,
  FlightStartTimeCell, type FlightCatalogueSortColumn } from '@/features/flights/FlightCatalogueCells';
import { flightQueryKeys } from '@/api/flightQueries';
import { useFlightCatalogue } from '@/features/flights/useFlightCatalogue';
import { formatRouteOd } from '@/domain/features';
import { FLIGHT_COLORS as colors } from '@/domain/palette';
import { cn } from '@/lib/utils';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { routeGeometryOptions } from '@/api/routeQueries';
import { ROUTE_COMPARISON_LIMIT, useRouteComparison } from '@/state/routes/useRouteComparison';
import { isAborted } from '@/features/map/mapEntries';

export interface SupportPage {
  routeId: string;
  page: number;
  pageSize: number;
  sort: TableSortState<FlightCatalogueSortColumn>;
  scrollTop: number;
}

interface RouteFlightsPanelProps {
  inspection?: RouteTableInspection;
  memory?: MutableRefObject<SupportPage | null>;
  suspended?: boolean;
  routeId: string;
  splitView: boolean;
  onOpenDetail(flightKey: string): void;
  onClose(): void;
}

export function RouteFlightsPanel(props: RouteFlightsPanelProps) {
  return <RouteFlightsCatalogue key={props.routeId} {...props} />;
}

function RouteFlightsCatalogue({
  routeId, inspection, memory, suspended,
  splitView,
  onOpenDetail,
  onClose,
}: RouteFlightsPanelProps) {
  const saved = memory?.current?.routeId === routeId ? memory.current : null;
  const panel = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (!suspended) panel.current?.focus({ preventScroll: true });
  }, [suspended]);
  const mapRoutes = useMapLayerStore(store => store.routesLayer.entries);
  const comparison = useRouteComparison();
  const isCurrentComparison = comparison.routeId === routeId;
  const comparisonFlightKeys = useMemo(() => isCurrentComparison ? comparison.flightKeys : [], [isCurrentComparison, comparison.flightKeys]);
  const comparisonError = isCurrentComparison ? comparison.error : null;
  useEffect(() => {
    if (comparisonError) showError(comparisonError.message);
  }, [comparisonError]);
  const autoOverlayOnStep = useRouteInspectionStore(store => store.autoOverlayOnStep);
  const queryClient = useQueryClient();
  const selectedKey = useRouteInspectionStore(store => store.selectedComparisonKey);
  const selectedRow = useRef<HTMLTableRowElement>(null);
  const [pinning, setPinning] = useState<string | null>(null);
  const mapFlights = useMapLayerStore(store => store.flightsLayer.entries);
  const { pinFlight, ensureRoute } = useMapEntries(routeId);
  const [page, setPage] = useState(saved?.page ?? 1);
  const [pageSize, setPageSize] = useState(saved?.pageSize ?? 20);
  const [sort, setSort] = useState<TableSortState<FlightCatalogueSortColumn>>(saved?.sort ?? {
    sortBy: 'start_time', sortDir: 'desc',
  });
  useLayoutEffect(() => {
    const container = panel.current?.querySelector('.workbench-table-container');
    if (!container || !memory) return;
    const previous = memory.current;
    if (previous?.routeId === routeId && previous.page === page && previous.pageSize === pageSize && previous.sort === sort) {
      container.scrollTop = previous.scrollTop;
    } else container.scrollTop = 0;
    return () => {
      memory.current = { routeId, page, pageSize, sort, scrollTop: container.scrollTop };
    };
  }, [memory, routeId, page, pageSize, sort]);
  const flightsQuery = useFlightCatalogue({
    route_id: routeId, page, page_size: pageSize,
    sort_by: sort.sortBy, sort_dir: sort.sortDir,
  }, setPage);
  const routeQuery = useQuery(routeGeometryOptions(routeId));
  const pageError = flightsQuery.pageError;
  useEffect(() => { selectedRow.current?.scrollIntoView({ block: 'nearest' }); },
    [selectedKey, flightsQuery.dataUpdatedAt]);
  const toggleSort = (column: FlightCatalogueSortColumn) => {
    setSort(current => cycleTableSort(current, column));
    setPage(1);
  };

  const data = flightsQuery.data ?? null;
  const route = routeQuery.data?.route ?? null;
  const items = data?.items ?? [];
  const loading = flightsQuery.isFetching;
  const error = routeQuery.error?.message || (!pageError ? flightsQuery.error?.message : '') || '';
  const batchLoading = isCurrentComparison && comparison.loading;
  const canToggle = isCurrentComparison || Boolean(route && data?.total);
  const comparisonLabel = comparisonFlightKeys.length
    ? `清除比对（${comparisonFlightKeys.length}）` : '清除比对';
  const routeOnMap = route ? mapRoutes.has(route.route_id) : false;

  const ensureRouteOnMap = async (target: RouteItem, focus = false) => {
    if (focus && inspection?.keys.includes(target.route_id)) {
      inspection.locateSupportRoute(target.route_id);
      return true;
    }
    try {
      const ready = await ensureRoute({ ...target, label: formatRouteOd(target) });
      if (ready && focus) mapActions.focusRoute({ routeId: target.route_id, preserveView: splitView });
      return ready;
    } catch (error) {
      if (!isAborted(error)) showError(error instanceof Error ? error.message : '路径加载失败');
      return false;
    }
  };

  const handleOverlayTop = () => {
    if (canToggle) routeInspectionActions.toggleTopComparison(routeId);
  };

  const handleToggleFlight = (item: FlightItem) => {
    routeInspectionActions.toggleComparisonFlight(routeId, item.flight_key, comparisonFlightKeys);
  };
  const selectFlight = useCallback((item: FlightItem) => {
    routeInspectionActions.selectComparisonFlight(item.flight_key);
    if (!comparisonFlightKeys.includes(item.flight_key)) {
      routeInspectionActions.toggleComparisonFlight(routeId, item.flight_key, comparisonFlightKeys);
    }
  }, [comparisonFlightKeys, routeId]);
  const handlePin = async (item: FlightItem) => {
    setPinning(item.flight_key);
    try {
      await pinFlight(item.flight_key, formatFlightLabel(item));
    } finally {
      setPinning(current => (current === item.flight_key ? null : current));
    }
  };

  const routeIndex = inspection?.keys.indexOf(routeId) ?? -1;
  const canStep = (delta: -1 | 1) => Boolean(inspection && !inspection.loading && routeIndex >= 0
    && (inspection.keys[routeIndex + delta] || (delta < 0 ? inspection.page > 1 : inspection.page < inspection.totalPages)));
  const stepRoute = (delta: -1 | 1) => {
    if (!inspection || !canStep(delta)) return;
    const next = inspection.keys[routeIndex + delta];
    if (next) inspection.select(next);
    else inspection.changePage(delta, delta < 0);
  };
  const reviewReady = Boolean(inspection && !inspection.savingReview && route?.matches_current_graph);
  const review = (status: 'verified' | 'rejected') => {
    if (reviewReady) void inspection?.review(routeId, status);
  };
  const pendingStep = useRef<-1 | 1 | null>(null);
  const stepFlight = (delta: -1 | 1) => {
    const index = items.findIndex(item => item.flight_key === selectedKey);
    const next = items[index < 0 ? (delta < 0 ? items.length - 1 : 0) : index + delta];
    if (next) selectFlight(next);
    else if (page + delta > 0 && page + delta <= (data?.total_pages ?? 0)) {
      pendingStep.current = delta;
      setPage(page + delta);
    }
  };
  useEffect(() => {
    if (!pendingStep.current || loading) return;
    const item = pendingStep.current > 0 ? data?.items[0] : data?.items.at(-1);
    pendingStep.current = null;
    if (!error && data?.page === page && item) selectFlight(item);
  }, [data, loading, error, page, selectFlight]);
  useKeyboardShortcuts([
    shortcut('compare', () => routeInspectionActions.toggleTopComparison(routeId)),
    shortcut('previousPage', () => inspection?.changePage(-1), Boolean(inspection && inspection.page > 1)),
    shortcut('nextPage', () => inspection?.changePage(1), Boolean(inspection && inspection.page < inspection.totalPages)),
    shortcut('related', onClose),
    shortcut('backToRoutes', onClose),
    shortcut('previousRoute', () => stepRoute(-1), canStep(-1)),
    shortcut('nextRoute', () => stepRoute(1), canStep(1)),
    shortcut('previousSupport', () => stepFlight(-1), !loading && !!items.length),
    shortcut('nextSupport', () => stepFlight(1), !loading && !!items.length),
    shortcut('verify', () => review('verified'), reviewReady),
    shortcut('reject', () => review('rejected'), reviewReady),
    shortcut('verifyNext', () => void inspection?.reviewNext('verified'), reviewReady && inspection?.isolatedKey === routeId),
    shortcut('rejectNext', () => void inspection?.reviewNext('rejected'), reviewReady && inspection?.isolatedKey === routeId),
  ], { scope: 'inspection', contexts: ['route-flights', 'routes'], enabled: !suspended });

  return (
    <section ref={panel} tabIndex={-1} data-shortcut-context="route-flights" className="main-view relative flex h-full min-h-0 w-full flex-col bg-background">
      <ViewHeader>
        <Button variant="outline" size="sm" onClick={onClose} title={shortcutHint('backToRoutes')}>
          <ArrowLeft />路径库
        </Button>
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h2 className="m-0 truncate text-[15px] leading-tight font-semibold text-foreground">支撑航班</h2>
            {route && <StatusBadge tone={routeStatusPresentation(route.status).tone}>{routeStatusPresentation(route.status).label}</StatusBadge>}
          </div>
          {route && (
            <p className="m-0 mt-0.5 truncate font-mono text-[11px] leading-tight text-muted-foreground" title={route.route_id}>
              {formatRouteOd(route)}
            </p>
          )}
        </div>
        <ControlGroup>
          <IconActionButton
            variant="ghost"
            size="icon-xs"
            label="刷新支撑航班"
            tooltip="刷新支撑航班"
            disabled={loading}
            onClick={() => void queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() })}
          >
            <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
          </IconActionButton>
          {inspection && <>
            <IconActionButton label="上一条路径" tooltip={shortcutHint('previousRoute')} disabled={!canStep(-1)} onClick={() => stepRoute(-1)}><CaretLeft /></IconActionButton>
            <IconActionButton label="下一条路径" tooltip={shortcutHint('nextRoute')} disabled={!canStep(1)} onClick={() => stepRoute(1)}><CaretRight /></IconActionButton>
          </>}
        </ControlGroup>
      </ViewHeader>

      {route && (
        <PanelSection className="text-xs">
          <ControlGroup>
            <MetricGrid>
              <span>{Math.round(route.total_length_m)} m</span>
              <span>{route.edge_count} 条边</span>
              <span>{data?.total ?? route.flight_count} 架次</span>
            </MetricGrid>
            {inspection && <>
              <Button size="sm" variant="outline" title={shortcutHint('verify')} disabled={!reviewReady || route.status === 'verified'} onClick={() => review('verified')}>通过</Button>
              <Button size="sm" variant="destructive-outline" title={shortcutHint('reject')} disabled={!reviewReady || route.status === 'rejected'} onClick={() => review('rejected')}>拒绝</Button>
            </>}
          </ControlGroup>
          <ControlGroup>
            <Button
              variant={isCurrentComparison ? 'secondary' : 'default'}
              size="sm"
              disabled={!canToggle}
              title={shortcutHint('compare', isCurrentComparison ? '清除比对' : '叠加支撑航班')}
              onClick={handleOverlayTop}
            >
              {batchLoading ? <Spinner className="h-3 w-3" /> : <Layers className="h-3.5 w-3.5" />}
              <span>
                {isCurrentComparison
                  ? comparisonLabel
                  : (data?.total ?? 0) <= ROUTE_COMPARISON_LIMIT
                    ? `比对全部（${data?.total ?? 0}）`
                    : `比对最近 ${ROUTE_COMPARISON_LIMIT} 架次`}
              </span>
            </Button>
            {route.matches_current_graph && (
              <Button
                variant="outline"
                size="sm"
                disabled={batchLoading}
                onClick={() => void ensureRouteOnMap(route, true)}
              >
                <Route className="h-3.5 w-3.5" />
                <span>{inspection?.keys.includes(route.route_id) || routeOnMap ? '定位路径' : '加入地图'}</span>
              </Button>
            )}
          </ControlGroup>

          <div className="flex items-center justify-between gap-2 pt-0.5">
            <Label
              className="flex cursor-pointer items-center gap-1.5 text-[11px] font-normal text-muted-foreground hover:text-foreground"
              title="切换路径时自动叠加轨迹"
            >
              <Checkbox
                checked={autoOverlayOnStep}
                onCheckedChange={checked => routeInspectionActions.setAutoOverlayOnStep(checked === true)}
              />
              <span>巡检叠加最近 {ROUTE_COMPARISON_LIMIT} 架次</span>
            </Label>
          </div>
        </PanelSection>
      )}

      <DataTableContainer loading={loading || routeQuery.isFetching}>
        {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
          <Table actionSlots={3}>
            <TableHeader>
              <TableRow>
                <TableHead kind="identifier">航班</TableHead>
                <FlightCatalogueSortHead column="start_time" active={sort.sortBy === 'start_time'}
                  direction={sort.sortDir} disabled={loading} onToggle={() => toggleSort('start_time')} />
                <FlightCatalogueSortHead column="point_count" active={sort.sortBy === 'point_count'}
                  direction={sort.sortDir} disabled={loading} onToggle={() => toggleSort('point_count')} />
                <FlightCatalogueSortHead column="effective_point_count" active={sort.sortBy === 'effective_point_count'}
                  direction={sort.sortDir} disabled={loading} onToggle={() => toggleSort('effective_point_count')} />
                <TableActionHead>操作</TableActionHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map(item => {
                const comparisonEntry = isCurrentComparison ? comparison.trajectories.get(item.flight_key) : undefined;
                const desiredSlot = isCurrentComparison ? comparisonFlightKeys.indexOf(item.flight_key) : -1;
                const pending = isCurrentComparison && comparison.pendingFlightKeys.has(item.flight_key) && !comparisonEntry;
                const overlaid = desiredSlot >= 0;
                const slotColor = desiredSlot >= 0 ? colors[desiredSlot % colors.length] : undefined;
                return (
                  <TableRow key={item.flight_key} data-flight-key={item.flight_key}
                    ref={selectedKey === item.flight_key ? selectedRow : undefined}
                    data-current={selectedKey === item.flight_key}
                    onClick={event => {
                      if (!(event.target as HTMLElement).closest('button')) void selectFlight(item);
                    }}
                    onMouseEnter={() => useMapLayerStore.getState().setHoveredTarget({ kind: 'flight', key: item.flight_key })}
                    onMouseLeave={() => useMapLayerStore.getState().setHoveredTarget(null)}
                    className="workbench-state-item group cursor-pointer"
                  >
                    <FlightIdentifierCell item={item} color={slotColor}
                      onActivate={() => void selectFlight(item)} />
                    <FlightStartTimeCell item={item} />
                    <FlightObservationCountCell item={item} onOpen={() => onOpenDetail(item.flight_key)} />
                    <FlightObservationCountCell item={item} effective onOpen={() => onOpenDetail(item.flight_key)} />
                    <TableActionCell>
                      <TableActions>
                        <IconActionButton inline label="查看观测记录" onClick={() => void onOpenDetail(item.flight_key)}>
                          <FileText />
                        </IconActionButton>
                        <IconActionButton inline active={overlaid} disabled={batchLoading} busy={pending}
                          label={overlaid ? '取消比对' : '参与比对'} onClick={() => void handleToggleFlight(item)}>
                          {overlaid ? <Eye /> : <EyeSlash />}
                        </IconActionButton>
                        <IconActionButton inline active={mapFlights.has(item.flight_key)}
                          disabledReason={mapFlights.has(item.flight_key) ? '已加入地图' : undefined}
                          busy={pinning === item.flight_key}
                          label={mapFlights.has(item.flight_key) ? '已加入地图' : '加入地图'}
                          disabled={mapFlights.has(item.flight_key) || pinning === item.flight_key}
                          onClick={() => void handlePin(item)}><PushPin /></IconActionButton>
                      </TableActions>
                    </TableActionCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        {!loading && !error && items.length === 0 && <Empty className="py-12">
          <EmptyDescription>暂无支撑航班</EmptyDescription>
        </Empty>}
      </DataTableContainer>
      <PaginationFooter>
        <TablePagination page={data?.page || 0} totalPages={data?.total_pages ?? 0}
          totalItems={data?.total ?? 0} itemLabel="架次" pageSize={pageSize} disabled={loading}
          onPageChange={flightsQuery.changePage} onPageSizeChange={size => { setPageSize(size); setPage(1); }} />
      </PaginationFooter>
    </section>
  );
}
