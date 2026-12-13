import { formatFlightLabel } from '@/domain/features';
import { ControlGroup, PanelSection, MetricGrid } from '@/components/ui/control-layout';
import { Card } from '@/components/ui/card';
import { StatusBadge } from '@/components/ui/status-badge';
import { routeStatusPresentation } from '@/domain/statusPresentation';
import { useRouteWorkspaceInspection } from './RouteWorkspace';
import { useEffect, useRef, useState } from 'react';
import { Eye, EyeSlash, PushPin } from '@phosphor-icons/react';
import { showError } from '@/state/notifications/useStatusStore';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import { shortcutHint } from '@/domain/shortcuts';
import type { FlightItem, RouteItem } from '@/api/types';
import { useMapEntries } from '@/features/map/useMapEntries';
import { mapActions } from '@/state/map/mapActions';
import { showStatus } from '@/state/notifications/useStatusStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { FileText, Stack as Layers, ArrowsClockwise as RefreshCw, Path as Route, X } from '@phosphor-icons/react';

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
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import { ROUTE_COMPARISON_LIMIT, useRouteComparisonOverlay } from './useRouteComparisonOverlay';

interface RouteFlightsPanelProps {
  routeId: string;
  splitView: boolean;
  onOpenDetail(flightKey: string): Promise<void>;
  onClose(): void;
}

export function RouteFlightsPanel(props: RouteFlightsPanelProps) {
  return <RouteFlightsCatalogue key={props.routeId} {...props} />;
}

function RouteFlightsCatalogue({
  routeId,
  splitView,
  onOpenDetail,
  onClose,
}: RouteFlightsPanelProps) {
  const inspection = useRouteWorkspaceInspection();
  const mapRoutes = useMapLayerStore(store => store.routesLayer.entries);
  const comparisonRouteId = useRouteInspectionStore(store => store.comparisonRouteId);
  const { trajectories: comparisonTrajectories, flightKeys: comparisonFlightKeys, pendingFlightKeys } = useRouteComparison();
  const autoOverlayOnStep = useRouteInspectionStore(store => store.autoOverlayOnStep);
  const queryClient = useQueryClient();
  const selectedKey = useRouteInspectionStore(store => store.selectedComparisonKey);
  const selectedRow = useRef<HTMLTableRowElement>(null);
  const [pinning, setPinning] = useState<string | null>(null);
  const mapFlights = useMapLayerStore(store => store.flightsLayer.entries);
  const { loadFlight, ensureRoute } = useMapEntries(routeId);
  const {
    loadingRouteId,
    toggleTopFlights,
    toggleSingleFlight,
  } = useRouteComparisonOverlay();

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sort, setSort] = useState<TableSortState<FlightCatalogueSortColumn>>({
    sortBy: 'start_time', sortDir: 'desc',
  });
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

  const handleOverlayTop = () => {
    if (!route || !data?.total) return;
    toggleTopFlights(routeId);
  };

  const selectFlight = (item: FlightItem) => {
    routeInspectionActions.selectComparisonFlight(item.flight_key);
    if (!comparisonFlightKeys.includes(item.flight_key)) toggleSingleFlight(routeId, item);
  };
  const pinFlight = async (item: FlightItem) => {
    setPinning(item.flight_key);
    try {
      const value = await loadFlight({ ...item, label: formatFlightLabel(item) });
      if (!useMapLayerStore.getState().flightsLayer.entries.has(item.flight_key)) mapActions.setFlight({ key: item.flight_key, value });
    } catch (error) {
      if (!(error instanceof DOMException && error.name === 'AbortError')) {
        showError(error instanceof Error ? error.message : String(error));
      }
    } finally {
      setPinning(current => (current === item.flight_key ? null : current));
    }
  };
  const handleToggleFlight = (item: FlightItem) => {
    toggleSingleFlight(routeId, item);
  };

  useKeyboardShortcuts([
    shortcut('compare', handleOverlayTop, !batchLoading && Boolean(data?.total)),
    shortcut('related', onClose),
  ], { scope: 'inspection', contexts: ['route-flights'] });

  const handleClearComparison = () => {
    if (overlaidCount === 0) return;
    routeInspectionActions.clearComparison();
    showStatus(`已清除 ${overlaidCount} 条路径比对轨迹`);
  };

  return (
    <aside data-shortcut-context="route-flights" className="relative flex h-full min-h-0 w-full flex-col bg-background">
      <ViewHeader>
        <div className="min-w-0">
          <h2 className="m-0 truncate text-[15px] leading-tight font-semibold text-foreground">支撑航班</h2>
          {route && (
            <p className="m-0 mt-0.5 truncate text-[11px] leading-tight text-muted-foreground" title={route.route_id}>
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
          <IconActionButton variant="ghost" size="icon-xs" label="关闭支撑航班" onClick={onClose}>
            <X className="h-4 w-4" />
          </IconActionButton>
        </ControlGroup>
      </ViewHeader>

      {route && (
        <PanelSection className="text-xs">
          <MetricGrid>
            <Card className="p-2">
              <strong className="block text-sm leading-tight font-semibold text-foreground">
                {Math.round(route.total_length_m)} m
              </strong>
              <span className="mt-0.5 block text-[11px] text-muted-foreground">路径长度</span>
            </Card>
            <Card className="p-2">
              <strong className="block text-sm leading-tight font-semibold text-foreground">
                {route.edge_count}
              </strong>
              <span className="mt-0.5 block text-[11px] text-muted-foreground">边数</span>
            </Card>
            <Card className="p-2">
              <strong className="block text-sm leading-tight font-semibold text-primary">
                {data?.total ?? 0}
              </strong>
              <span className="mt-0.5 block text-[11px] text-muted-foreground">支撑架次</span>
            </Card>
          </MetricGrid>

          <ControlGroup className="justify-between">
            <ControlGroup>
              <Button
                variant={overlaidCount > 0 ? 'secondary' : 'default'}
                size="sm"
                disabled={batchLoading || !data?.total}
                title={shortcutHint('compare', overlaidCount > 0 ? '清除比对' : '叠加支撑航班')}
                onClick={() => void handleOverlayTop()}
              >
                {batchLoading ? <Spinner className="h-3 w-3" /> : <Layers className="h-3.5 w-3.5" />}
                <span>
                  {overlaidCount > 0
                    ? `清除比对（${overlaidCount}）`
                    : (data?.total ?? 0) <= ROUTE_COMPARISON_LIMIT
                      ? `比对全部（${data?.total ?? 0}）`
                      : `比对最近 ${ROUTE_COMPARISON_LIMIT} 条`}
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
                  <span>{inspection?.keys.includes(route.route_id) || routeOnMap ? '定位路径' : '路径上地图'}</span>
                </Button>
              )}
            </ControlGroup>
            <StatusBadge tone={routeStatusPresentation(route.status).tone}>{routeStatusPresentation(route.status).label}</StatusBadge>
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
              <span>巡检叠加最近 {ROUTE_COMPARISON_LIMIT} 条</span>
            </Label>
            {overlaidCount > 0 && (
              <Button
                variant="ghost"
                size="xs"
                className="text-muted-foreground hover:text-foreground"
                onClick={handleClearComparison}
              >
                清除
              </Button>
            )}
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
                const comparisonEntry = isCurrentComparison ? comparisonTrajectories.get(item.flight_key) : undefined;
                const desiredSlot = isCurrentComparison ? comparisonFlightKeys.indexOf(item.flight_key) : -1;
                const pending = isCurrentComparison && pendingFlightKeys.has(item.flight_key) && !comparisonEntry;
                const overlaid = Boolean(comparisonEntry) || pending;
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
                    <FlightObservationCountCell item={item} />
                    <FlightObservationCountCell item={item} effective />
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
                          onClick={() => void pinFlight(item)}><PushPin /></IconActionButton>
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
          totalItems={data?.total ?? 0} pageSize={pageSize} disabled={loading}
          onPageChange={flightsQuery.changePage} onPageSizeChange={size => { setPageSize(size); setPage(1); }} />
      </PaginationFooter>
    </aside>
  );
}
