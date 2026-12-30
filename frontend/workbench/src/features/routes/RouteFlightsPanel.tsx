import { useEffect, useLayoutEffect, useRef, useState, type MutableRefObject } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Crosshair, DotsThree } from '@phosphor-icons/react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { ControlGroup, PanelSection, SegmentedFilter, SegmentedFilterItem } from '@/components/ui/control-layout';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { StatusBadge } from '@/components/ui/status-badge';
import { IconActionButton, cycleTableSort, type TableSortState } from '@/components/ui/workbench-shell';
import { routeStatusPresentation } from '@/domain/statusPresentation';
import { shortcutHint } from '@/domain/shortcuts';
import { showError } from '@/state/notifications/useStatusStore';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import type { FlightCatalogueSortColumn } from '@/features/flights/FlightCatalogueCells';
import type { RouteTableInspection } from './useRouteTableInspection';
import { RelatedHeader, RelatedTable } from './RelatedTable';
import { flightQueryKeys } from '@/api/flightQueries';
import { useFlightCatalogue } from '@/features/flights/useFlightCatalogue';
import { formatRouteOd } from '@/domain/features';
import { routeGeometryOptions } from '@/api/routeQueries';
import { ROUTE_COMPARISON_LIMIT, useRouteComparison } from '@/state/routes/useRouteComparison';

export interface SupportPage {
  referenceOnly?: boolean;
  routeId: string;
  page: number;
  pageSize: number;
  sort: TableSortState<FlightCatalogueSortColumn>;
  scrollTop: number;
}

interface RouteFlightsPanelProps {
  inspection: RouteTableInspection;
  memory: MutableRefObject<SupportPage | null>;
  routeId: string;
  onOpenDetail(flightKey: string): void;
  onClose(): void;
}

export function RouteFlightsPanel(props: RouteFlightsPanelProps) {
  return <RouteFlightsCatalogue key={props.routeId} {...props} />;
}

function RouteFlightsCatalogue({
  routeId, inspection, memory,
  onOpenDetail,
  onClose,
}: RouteFlightsPanelProps) {
  const saved = memory.current?.routeId === routeId ? memory.current : null;
  const panel = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    panel.current?.focus({ preventScroll: true });
  }, []);
  const comparison = useRouteComparison();
  const isCurrentComparison = comparison.routeId === routeId;
  const comparisonError = isCurrentComparison ? comparison.error : null;
  useEffect(() => {
    if (comparisonError) showError(comparisonError.message);
  }, [comparisonError]);
  const autoOverlayOnStep = useRouteInspectionStore(store => store.autoOverlayOnStep);
  const queryClient = useQueryClient();
  const selectedKey = useRouteInspectionStore(store => store.selectedComparisonKey);
  const [more, setMore] = useState(false);
  const [page, setPage] = useState(saved?.page ?? 1);
  const [referenceOnly, setReferenceOnly] = useState(saved?.referenceOnly ?? false);
  const [pageSize, setPageSize] = useState(saved?.pageSize ?? 20);
  const [sort, setSort] = useState<TableSortState<FlightCatalogueSortColumn>>(saved?.sort ?? {
    sortBy: 'start_time', sortDir: 'desc',
  });
  useLayoutEffect(() => {
    const container = panel.current?.querySelector('.workbench-table-container');
    if (!container) return;
    const previous = memory.current;
    if (previous?.routeId === routeId && previous.referenceOnly === referenceOnly && previous.page === page && previous.pageSize === pageSize && previous.sort === sort) {
      container.scrollTop = previous.scrollTop;
    } else container.scrollTop = 0;
    return () => {
      memory.current = { routeId, page, pageSize, sort, referenceOnly, scrollTop: container.scrollTop };
    };
  }, [memory, routeId, page, pageSize, sort, referenceOnly]);
  const flightsQuery = useFlightCatalogue({
    route_id: routeId, reference_only: referenceOnly || undefined, page, page_size: pageSize,
    sort_by: sort.sortBy, sort_dir: sort.sortDir,
  }, setPage);
  const routeQuery = useQuery(routeGeometryOptions(routeId));
  const pageError = flightsQuery.pageError;
  const toggleSort = (column: FlightCatalogueSortColumn) => {
    setSort(current => cycleTableSort(current, column));
    setPage(1);
  };

  const data = flightsQuery.data ?? null;
  const route = routeQuery.data?.route ?? null;
  const items = data?.items ?? [];
  const loading = flightsQuery.isFetching;
  const error = routeQuery.error?.message || (!pageError ? flightsQuery.error?.message : '') || '';
  const overlay = {
    keys: isCurrentComparison ? comparison.flightKeys : [],
    fixed: isCurrentComparison ? comparison.fixed : [],
    current: selectedKey, comparing: isCurrentComparison,
    loading: isCurrentComparison && comparison.loading,
    choose: (key: string) => routeInspectionActions.preview(routeId, key),
    updateFixed: (keys: string[]) => routeInspectionActions.updateFixed(routeId, keys),
    compare: () => routeInspectionActions.toggleTopComparison(routeId),
  };
  const routeIndex = inspection.navigationKeys.indexOf(routeId);
  const canStep = (delta: -1 | 1) => Boolean(!inspection.loading && routeIndex >= 0
    && inspection.navigationKeys[routeIndex + delta]);
  return (
    <section ref={panel} tabIndex={-1} data-shortcut-context="route-flights" className="main-view relative flex h-full min-h-0 w-full flex-col bg-background">
      <RelatedHeader title="支撑航班" count={data?.total ?? 0} comparison={overlay}
          loading={loading || routeQuery.isFetching}
          refresh={() => void queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() })}
          previous={canStep(-1) ? () => inspection.step(-1) : undefined}
          next={canStep(1) ? () => inspection.step(1) : undefined} back={onClose}>
        {route && <>
          <strong className="truncate font-mono text-sm font-semibold text-foreground" title={route.route_id}>
            {formatRouteOd(route)}
          </strong>
          <StatusBadge tone={routeStatusPresentation(route.status).tone}>{routeStatusPresentation(route.status).label}</StatusBadge>
        </>}
      </RelatedHeader>
      <PanelSection>
        <ControlGroup className="justify-between">
          <SegmentedFilter role="group" aria-label="支撑范围">
            {[false,true].map(value => <SegmentedFilterItem key={String(value)}
              pressed={referenceOnly === value} aria-pressed={referenceOnly === value}
              onClick={() => { setReferenceOnly(value); setPage(1); }}>
              {value ? '参考样本' : '全部匹配'}
            </SegmentedFilterItem>)}
          </SegmentedFilter>
          <ControlGroup spacing="inline">
            {route?.matches_current_graph && <IconActionButton label="定位路径" tooltip={shortcutHint('focus', '定位路径')}
              onClick={() => inspection.locateSupportRoute(routeId)}><Crosshair /></IconActionButton>}
            <Popover open={more} onOpenChange={setMore}>
              <PopoverTrigger asChild><IconActionButton label="更多操作"><DotsThree /></IconActionButton></PopoverTrigger>
              <PopoverContent align="end" padding="menu" className="w-auto"
                onCloseAutoFocus={event => {
                  event.preventDefault();
                  panel.current?.focus({ preventScroll: true });
                }}>
                <ControlGroup>
                  <Button size="sm" variant="outline" title={shortcutHint('verify')} disabled={!inspection.canReview(routeId, 'verified')}
                    onClick={() => { setMore(false); void inspection.review(routeId, 'verified'); }}>通过</Button>
                  <Button size="sm" variant="destructive-outline" title={shortcutHint('reject')} disabled={!inspection.canReview(routeId, 'rejected')}
                    onClick={() => { setMore(false); void inspection.review(routeId, 'rejected'); }}>拒绝</Button>
                </ControlGroup>
                <Label className="flex items-center gap-2">
                  <Checkbox checked={autoOverlayOnStep}
                    onCheckedChange={checked => routeInspectionActions.setAutoOverlayOnStep(checked === true)} />
                  巡检叠加最近 {ROUTE_COMPARISON_LIMIT} 架次
                </Label>
              </PopoverContent>
            </Popover>
          </ControlGroup>
        </ControlGroup>
      </PanelSection>

      <RelatedTable key={String(referenceOnly)} scope="route-flights" comparison={overlay}
        loading={loading || routeQuery.isFetching} page={data?.page ?? page} pages={data?.total_pages ?? 0}
        count={data?.total ?? 0} size={pageSize} setSize={setPageSize}
        changePage={flightsQuery.changePage} back={onClose} empty="暂无支撑航班"
        error={error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
        data={{ rows: items, sort, toggleSort, open: onOpenDetail }} />
    </section>
  );
}
