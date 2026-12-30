import { useLayoutEffect, useRef, useState } from 'react';
import type { StemItem } from '@/api/types';
import { TableCell } from '@/components/ui/table';
import { SortableTableHead, cycleTableSort, type TableSortState } from '@/components/ui/workbench-shell';
import { MOVEMENT_LABELS } from '@/domain/palette';
import type { FlightCatalogueSortColumn } from '@/features/flights/FlightCatalogueCells';
import { useFlightCatalogue } from '@/features/flights/useFlightCatalogue';
import { RelatedTable, RelatedHeader } from './RelatedTable';
import { showStemDetail, type StemDetail } from '@/state/routes/useStemMode';
import type { Stems } from './StemWorkspace';

const columns = ['route_id', 'stand_ref', 'link_id', 'total_length_m', 'reference_count'] as const;
const labels = ['完整路径', '机位', '连接段', '长度 (m)', '参考架次'];
type RouteColumn = typeof columns[number];

export function StemDetailPanel({ item, detail, stems }: {
  item: StemItem;
  detail: StemDetail;
  stems: Stems;
}) {
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [sort, setSort] = useState<TableSortState<FlightCatalogueSortColumn>>({ sortBy: 'start_time', sortDir: 'desc' });
  const [order, setOrder] = useState<TableSortState<RouteColumn>>({ sortBy: null, sortDir: 'asc' });
  const panel = useRef<HTMLElement>(null);
  const flights = detail === 'flights';
  const scope = flights ? 'stem-flights' : 'stem-routes';
  const back = () => showStemDetail(null);
  const { comparison, navigation } = stems;
  const samples = useFlightCatalogue({
    stem_id: item.stem_id, reference_only: true, page, page_size: size,
    sort_by: sort.sortBy, sort_dir: sort.sortDir,
  }, setPage, { enabled: flights });
  const column = order.sortBy;
  const routes = !flights && column ? [...item.routes].sort((a, b) => {
    const x = a[column], y = b[column];
    const diff = typeof x === 'number' && typeof y === 'number' ? x - y : String(x ?? '').localeCompare(String(y ?? ''));
    return order.sortDir === 'desc' ? -diff : diff;
  }) : item.routes;
  const members = routes.slice((page - 1) * size, page * size);
  const count = flights ? samples.data?.total ?? 0 : routes.length;
  const pages = Math.ceil(count / size);
  const loading = flights && samples.isFetching;
  const changePage = flights ? samples.changePage : setPage;
  const rows = samples.data?.items ?? [];
  useLayoutEffect(() => { panel.current?.focus({ preventScroll: true }); }, []);
  const stepIndex = navigation.navigationKeys.indexOf(item.stem_id);
  const title = flights ? '参考航班' : '关联完整路径';
  return <section ref={panel} tabIndex={-1} data-shortcut-context={scope}
    className="main-view absolute inset-0 flex min-h-0 flex-col bg-background">
    <RelatedHeader comparison={comparison} title={title} count={count} loading={loading || stems.loading}
        refresh={() => flights ? void samples.refetch() : void stems.refresh()}
        previous={stepIndex > 0 ? () => navigation.step(-1) : undefined}
        next={navigation.navigationKeys[stepIndex + 1] ? () => navigation.step(1) : undefined} back={back}>
      <span className="font-mono">{item.stem_id}</span>
      <span>{MOVEMENT_LABELS[item.movement]}</span><span>{item.runway_ref}</span>
      {comparison.error && <span role="alert">叠加失败</span>}
    </RelatedHeader>
    <RelatedTable scope={scope} comparison={comparison} loading={loading || stems.loading}
      page={flights ? samples.data?.page ?? page : page} pages={pages} count={count} size={size} setSize={setSize} changePage={changePage} back={back}
      empty={flights ? samples.isError ? '参考航班加载失败' : '暂无参考航班' : '暂无关联完整路径'}
      data={flights ? {
        rows, sort, toggleSort: key => { setSort(previous => cycleTableSort(previous, key)); setPage(1); },
      } : {
        ids: members.map(route => route.route_id),
        headings: columns.map((key, i) => <SortableTableHead key={key} kind={i < 3 ? 'identifier' : 'numeric'}
          label={labels[i]} active={column === key} direction={order.sortDir}
          onToggle={() => { setOrder(previous => cycleTableSort(previous, key)); setPage(1); }} />),
        cells: i => {
          const route = members[i];
          return <>
            <TableCell kind="identifier">{route.route_id}</TableCell>
            <TableCell kind="identifier">{route.stand_ref}</TableCell>
            <TableCell kind="identifier">{route.link_id ?? '—'}</TableCell>
            <TableCell kind="numeric">{Math.round(route.total_length_m)}</TableCell>
            <TableCell kind="numeric">{route.reference_count}</TableCell>
          </>;
        },
      }} />
  </section>;
}
