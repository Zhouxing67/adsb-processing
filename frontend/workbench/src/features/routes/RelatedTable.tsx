import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useHotkeys } from '@tanstack/react-hotkeys';
import { ArrowsClockwise, CaretLeft, CaretRight, Eye, EyeSlash, PushPin, PushPinSlash, Stack } from '@phosphor-icons/react';
import type { FlightItem } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { BulkActionBar, ControlGroup } from '@/components/ui/control-layout';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell, TableActionHead,
  TableActionCell, TableActions } from '@/components/ui/table';
import { DataTableContainer, IconActionButton, PaginationFooter, TablePagination, type TableSortState } from '@/components/ui/workbench-shell';
import { formatFlightLabel } from '@/domain/features';
import { FLIGHT_COLORS } from '@/domain/palette';
import { shortcutHint } from '@/domain/shortcuts';
import { referenceReason } from '@/domain/statusPresentation';
import { FlightCatalogueSortHead, FlightStartTimeCell, FlightIdentifierCell,
  type FlightCatalogueSortColumn } from '@/features/flights/FlightCatalogueCells';
import { SurfaceDetailsButton } from '@/features/flights/SurfaceDetailsButton';
import { MapBatchConfirmDialog } from '@/features/map/MapBatchConfirmDialog';
import { FLIGHT_BATCH_SIZE } from '@/features/map/mapEntries';
import { useMapBatchLoader } from '@/features/map/useMapBatchLoader';
import { useMapEntries } from '@/features/map/useMapEntries';
import { rowNavigation, shortcut } from '@/features/shared/inspectionShortcuts';
import { DetailViewHeader, SubviewCountCell } from '@/features/shared/TableSubview';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { ROUTE_COMPARISON_LIMIT } from '@/state/routes/useRouteComparison';
import { toggleFixed } from '@/state/routes/useRouteInspectionStore';

interface Comparison {
  keys: string[];
  fixed: string[];
  current: string | null;
  loading: boolean;
  comparing: boolean;
  choose(key: string): void;
  updateFixed(keys: string[]): void;
  compare(): void;
}

export function RelatedHeader({ comparison, title, count, refresh, loading, previous, next, back, children }: {
  back(): void; children: ReactNode;
  comparison: Comparison; title: string; count: number; loading: boolean;
  refresh(): void; previous?: () => void; next?: () => void;
}) {
  const parent = title === '支撑航班' ? '路径' : '主路径';
  const label = comparison.comparing
    ? comparison.keys.length ? `清除比对（${comparison.keys.length}）` : '清除比对'
    : title === '关联完整路径' || count <= ROUTE_COMPARISON_LIMIT
      ? `比对全部（${count}）` : `比对最近 ${ROUTE_COMPARISON_LIMIT} 架次`;
  return <DetailViewHeader title={title} parent={title === '支撑航班' ? '路径库' : '主路径'} onBack={back} actions={
    <ControlGroup wrap={false} spacing="inline">
      <IconActionButton size="icon-xs" label={'刷新' + title} busy={loading} onClick={refresh}><ArrowsClockwise /></IconActionButton>
      <IconActionButton size="icon-xs" label={'上一条' + parent} tooltip={shortcutHint('previousTask', '上一条' + parent)}
        disabled={!previous} onClick={previous}><CaretLeft /></IconActionButton>
      <IconActionButton size="icon-xs" label={'下一条' + parent} tooltip={shortcutHint('nextTask', '下一条' + parent)}
        disabled={!next} onClick={next}><CaretRight /></IconActionButton>
      <IconActionButton size="icon-xs" label={label} tooltip={shortcutHint('compare', label)} active={comparison.comparing}
        aria-pressed={comparison.comparing} disabled={!comparison.comparing && (!count || loading)}
        onClick={comparison.compare}><Stack /></IconActionButton>
    </ControlGroup>
  }>{children}</DetailViewHeader>;
}

function useRelatedMap(routes: boolean) {
  const entries = useMapLayerStore(state => routes ? state.routesLayer.entries : state.flightsLayer.entries);
  const { loadFlightsBatch, loadRoutesBatch } = useMapEntries();
  const flights = useMapBatchLoader({
    domain: 'flights', unitLabel: '航班', measureWord: '架次', batchSize: FLIGHT_BATCH_SIZE,
    fetchBatch: loadFlightsBatch,
    onCommitAdd: items => mapActions.appendFlights({
      entries: items.filter(({ key }) => !useMapLayerStore.getState().flightsLayer.entries.has(key)),
    }),
  });
  const paths = useMapBatchLoader({
    domain: 'routes', unitLabel: '完整路径', fetchBatch: loadRoutesBatch,
    onCommitAdd: items => mapActions.appendRoutes({
      entries: items.filter(({ key }) => !useMapLayerStore.getState().routesLayer.entries.has(key))
        .map(({ key, value }) => ({ routeId: key, value })),
    }),
  });
  const batch = routes ? paths : flights;
  const add = (keys: string[]) => {
    const missing = keys.filter(key => !entries.has(key));
    if (routes) paths.addItems(missing.map(route_id => ({ route_id })));
    else flights.addItems(missing.map(flight_key => ({ flight_key })));
  };
  const remove = (key: string) => routes ? mapActions.setRoute({ routeId: key, value: null })
    : mapActions.setFlight({ key, value: null });
  return { entries, add, remove, batch };
}

interface Props {
  scope: 'route-flights' | 'stem-flights' | 'stem-routes';
  comparison: Comparison;
  loading: boolean;
  page: number;
  pages: number;
  count: number;
  size: number;
  setSize(size: number): void;
  changePage(page: number): void;
  back(): void;
  empty: string;
  error?: ReactNode;
  data: {
    rows: FlightItem[]; sort: TableSortState<FlightCatalogueSortColumn>;
    toggleSort(key: FlightCatalogueSortColumn): void; open?(key: string): void;
  } | {
    ids: string[]; headings: ReactNode; cells(index: number): ReactNode;
  };
}

export function RelatedTable({ scope, comparison, loading, page, pages, count, size, setSize, changePage, back, empty, error, data }: Props) {
  const routes = 'ids' in data;
  const support = scope === 'route-flights';
  const keys = routes ? data.ids : data.rows.map(row => row.flight_key);
  const { entries, add, remove, batch } = useRelatedMap(routes);
  const busy = !!batch.addingProgress || !!batch.confirmDialog;
  const [checked, setChecked] = useState(new Set<string>());
  const check = (ids: string[], value: boolean) => setChecked(previous => {
    const next = new Set(previous);
    for (const id of ids) { if (value) next.add(id); else next.delete(id); }
    return next;
  });
  const all = keys.length > 0 && keys.every(key => checked.has(key));
  const some = keys.some(key => checked.has(key));
  const current = comparison.current;
  const index = keys.indexOf(current ?? '');
  const selected = useRef<HTMLTableRowElement>(null);
  useEffect(() => { selected.current?.scrollIntoView({ block: 'nearest' }); }, [current, page, index]);
  useEffect(() => () => useMapLayerStore.getState().setHoveredTarget(null), [page]);
  const toggle = (key: string) => comparison.updateFixed(toggleFixed(comparison.fixed, key));
  useHotkeys([
    shortcut('back', back),
    shortcut('previousPage', () => changePage(page - 1), !loading && page > 1),
    shortcut('nextPage', () => changePage(page + 1), !loading && page < pages),
    ...rowNavigation(index, keys.length, i => comparison.choose(keys[i]), !loading),
    shortcut('checkRow', () => check([keys[index]], !checked.has(keys[index])), !loading && index >= 0),
    shortcut('enter', () => {
      if (!routes && data.open) data.open(keys[index]);
      else toggle(keys[index]);
    }, !loading && index >= 0 && (support || !comparison.loading)),
  ], { scope });
  return <>
    {!!checked.size && <BulkActionBar active>
      <ControlGroup>
        <span>已选择 {checked.size} {routes ? '条路径' : '架次'}</span>
        <Button size="sm" disabled={comparison.loading || loading}
          onClick={() => comparison.updateFixed([...new Set([...comparison.fixed, ...checked])])}>叠加比对</Button>
        <Button size="sm" variant="outline" disabled={busy || loading || [...checked].every(key => entries.has(key))}
          onClick={() => add([...checked])}>加入地图</Button>
        <Button size="sm" variant="ghost" onClick={() => setChecked(new Set())}>取消选择</Button>
      </ControlGroup>
    </BulkActionBar>}
    <DataTableContainer loading={loading}>
      {error}
      <Table actionSlots={support ? 3 : 2} className={routes ? undefined : 'support-flights-table'}>
        <TableHeader><TableRow>
          <TableHead kind="selection"><Checkbox aria-label="全选本页" disabled={!keys.length || loading}
            checked={all || (some ? 'indeterminate' : false)} onCheckedChange={value => check(keys, value === true)} /></TableHead>
          {routes ? data.headings : <>
            <TableHead kind="identifier">航班</TableHead>
            {!support && <TableHead kind="identifier">机位</TableHead>}
            {(['start_time', 'point_count', 'effective_point_count'] as const).map(key =>
              <FlightCatalogueSortHead key={key} column={key} active={data.sort.sortBy === key}
                direction={data.sort.sortDir} disabled={loading} onToggle={() => data.toggleSort(key)} />)}
            {support && <TableHead kind="note">参考资格</TableHead>}
          </>}
          <TableActionHead aria-label="操作" />
        </TableRow></TableHeader>
        <TableBody>{keys.map((key, i) => {
          const flight = routes ? null : data.rows[i];
          const slot = comparison.keys.indexOf(key);
          const fixed = comparison.fixed.includes(key);
          const pinned = entries.has(key);
          const activate = () => { if (!loading) comparison.choose(key); };
          return <TableRow key={key} data-flight-key={flight ? key : undefined} data-related-key={key}
            ref={current === key ? selected : undefined} data-current={current === key}
            className="workbench-state-item group cursor-pointer"
            onClick={event => { if (!(event.target as HTMLElement).closest('button,[role="checkbox"]')) activate(); }}
            onMouseEnter={() => useMapLayerStore.getState().setHoveredTarget({ kind: routes ? 'route' : 'flight', key })}
            onMouseLeave={() => useMapLayerStore.getState().setHoveredTarget(null)}>
            <TableCell kind="selection"><Checkbox aria-label={'选择 ' + key} checked={checked.has(key)}
              disabled={loading} onCheckedChange={value => check([key], value === true)} /></TableCell>
            {routes ? data.cells(i) : flight && <>
              <FlightIdentifierCell item={flight} color={slot < 0 ? 'transparent' : FLIGHT_COLORS[slot % FLIGHT_COLORS.length]}
                onActivate={activate} />
              {!support && <TableCell kind="identifier">{flight.stand_position ?? '—'}</TableCell>}
              <FlightStartTimeCell item={flight} />
              {(['point_count', 'effective_point_count'] as const).map(field => data.open
                ? <SubviewCountCell key={field} count={flight[field]} label="查看观测记录" onOpen={() => data.open?.(key)} />
                : <TableCell key={field} kind="numeric">{flight[field]}</TableCell>)}
              {support && <TableCell kind="note">{referenceReason(flight.reference_reasons)}</TableCell>}
            </>}
            <TableActionCell><TableActions>
              {support && flight && <SurfaceDetailsButton flightKey={key} movement={flight.movement_type}
                label={formatFlightLabel(flight)} status={flight.match.status} />}
              <IconActionButton inline reveal="table" active={fixed} aria-pressed={fixed}
                label={fixed ? '取消固定比对' : '固定比对'} disabled={loading || comparison.loading}
                onClick={() => toggle(key)}>{fixed ? <Eye /> : <EyeSlash />}</IconActionButton>
              <IconActionButton inline reveal="table" active={pinned} aria-pressed={pinned}
                label={pinned ? '移出地图' : '加入地图'} disabled={busy || loading}
                onClick={() => pinned ? remove(key) : add([key])}>{pinned ? <PushPinSlash /> : <PushPin />}</IconActionButton>
            </TableActions></TableActionCell>
          </TableRow>;
        })}</TableBody>
      </Table>
      {!loading && !error && !keys.length && <Empty><EmptyDescription>{empty}</EmptyDescription></Empty>}
    </DataTableContainer>
    <PaginationFooter>
      <TablePagination page={count ? page : 0} totalPages={pages} totalItems={count}
        pageSize={size} disabled={loading} itemLabel={routes ? '条路径' : '架次'}
        onPageChange={changePage} onPageSizeChange={value => { setSize(value); changePage(1); }} />
    </PaginationFooter>
    <MapBatchConfirmDialog dialog={batch.confirmDialog} onClose={batch.dismissConfirm} />
  </>;
}
