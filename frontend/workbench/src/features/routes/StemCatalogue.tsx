import { useMemo, useState } from 'react';
import { ArrowsClockwise, Crosshair, PushPin, PushPinSlash } from '@phosphor-icons/react';
import type { StemItem } from '@/api/types';
import { useWorkbenchGraph } from '@/api/useWorkbenchQueries';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { FilterRow, SegmentedFilter, SegmentedFilterItem } from '@/components/ui/control-layout';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { Input } from '@/components/ui/input';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { StatusBadge } from '@/components/ui/status-badge';
import { Table, TableBody, TableRow, TableCell, TableHead, TableHeader, TableActions,
  TableActionCell, TableActionHead } from '@/components/ui/table';
import { DataTableContainer, FilterBar, IconActionButton, PaginationFooter, SortableTableHead,
  TablePagination, ViewHeader, cycleTableSort } from '@/components/ui/workbench-shell';
import { stemColor, MOVEMENT_LABELS } from '@/domain/palette';
import { SubviewCountCell, TableSubview } from '@/features/shared/TableSubview';
import { useCatalogueShortcuts } from '@/features/shared/useCatalogueShortcuts';
import { useTableMemory } from '@/features/shared/useTableMemory';
import { setStemMode, showStemDetail, useStemMode } from '@/state/routes/useStemMode';
import type { Stems } from './StemWorkspace';
import { StemDetailPanel } from './StemDetailPanel';

export function RouteModes() {
  const active = useStemMode(state => state.active);
  return <SegmentedFilter role="group" aria-label="路径库模式">
    <SegmentedFilterItem pressed={!active} onClick={() => setStemMode(false)}>完整路径</SegmentedFilterItem>
    <SegmentedFilterItem pressed={active} onClick={() => setStemMode(true)}>主路径</SegmentedFilterItem>
  </SegmentedFilter>;
}

const defaults = { query: '', movement: '', runways: [] as string[], stands: [] as string[], minimum: '' };
const columns = ['reference_count', 'routeCount', 'standCount', 'total_length_m'] as const;
const labels = ['参考架次', '完整路径', '覆盖机位', '长度 (m)'];
const options = (values: string[]) => [...new Set(values)].sort().map(value => ({ value, label: value }));

export function StemCatalogue({ stems, onOpenDetail }: { stems: Stems; onOpenDetail(key: string): void }) {
  const { graphId } = useWorkbenchGraph();
  const { filters, setFilters, page, pageSize, setPage, setPageSize, sort, setSort } =
    useTableMemory('stems', graphId, defaults, columns);
  const detail = useStemMode(state => state.detail);
  const [checked, setChecked] = useState(new Set<string>());
  const { items } = stems;
  const runways = useMemo(() => options(items.map(item => item.runway_ref)), [items]);
  const stands = useMemo(() => options(items.flatMap(item => item.routes.map(route => route.stand_ref))), [items]);
  const filtered = useMemo(() => {
    const text = filters.query.trim().toLowerCase();
    const key = sort.sortBy ?? 'reference_count';
    const order = sort.sortDir === 'asc' ? 1 : -1;
    return items.filter(item =>
      (!filters.movement || item.movement === filters.movement) &&
      (!filters.runways.length || filters.runways.includes(item.runway_ref)) &&
      (!filters.stands.length || item.routes.some(route => filters.stands.includes(route.stand_ref))) &&
      item.reference_count >= Number(filters.minimum) &&
      (!text || [item.stem_id, item.runway_ref, ...item.routes.flatMap(r => [r.route_id, r.stand_ref])]
        .some(value => value.toLowerCase().includes(text)))
    ).map(item => ({ ...item, standCount: new Set(item.routes.map(route => route.stand_ref)).size,
      routeCount: item.routes.length }))
      .sort((a, b) => order * (a[key] - b[key]) || a.stem_id.localeCompare(b.stem_id));
  }, [filters, items, sort]);
  const pages = Math.ceil(filtered.length / pageSize);
  const current = Math.min(page, pages || 1);
  const rows = filtered.slice((current - 1) * pageSize, current * pageSize);
  const selected = filtered.filter(item => checked.has(item.stem_id));
  const slots = new Map(stems.mapped.map((item, slot) => [item.stem_id, slot]));
  function patch(next: Partial<typeof defaults>) {
    setFilters({ ...filters, ...next });
    setPage(1);
    setChecked(new Set());
  }
  function check(group: StemItem[], value: boolean) {
    const next = new Set(checked);
    group.forEach(item => value ? next.add(item.stem_id) : next.delete(item.stem_id));
    setChecked(next);
  }
  useCatalogueShortcuts('stems', {
    canAppendPage: !detail && !!rows.length, appendPageToMap: () => stems.add(rows),
    page: current, setPage, loading: stems.loading || !!detail,
  }, pages);
  const focus = detail && stems.index.get(detail.id);
  return <TableSubview detail={focus && detail && <StemDetailPanel key={detail.routeId ?? detail.view}
    item={focus} detail={detail} stems={stems} onOpenDetail={onOpenDetail} />}>
    <section tabIndex={-1} data-shortcut-context="stems"
      className="main-view absolute inset-0 flex min-h-0 min-w-0 flex-col overflow-hidden bg-background">
      <ViewHeader>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-[15px] font-semibold">路径库</h2>
          <RouteModes />
          {stems.stale && <StatusBadge tone="warning" dot={false}>待重算</StatusBadge>}
        </div>
        <IconActionButton label="刷新主路径" busy={stems.loading} onClick={() => void stems.refresh()}><ArrowsClockwise /></IconActionButton>
      </ViewHeader>
      <FilterBar>
        <FilterRow>
          <Input data-table-search aria-label="搜索主路径" placeholder="路径 ID、跑道、机位" className="w-48"
            value={filters.query} onChange={event => patch({ query: event.target.value })} />
          <SegmentedFilter role="group" aria-label="主路径方向">
            {['', 'arrival', 'departure'].map(value => <SegmentedFilterItem key={value}
              pressed={filters.movement === value} onClick={() => patch({ movement: value })}>
              {MOVEMENT_LABELS[value] ?? '全部方向'}
            </SegmentedFilterItem>)}
          </SegmentedFilter>
          <MultiSelectFilter options={runways} value={filters.runways} onChange={runways => patch({ runways })}
            placeholder="全部跑道" searchPlaceholder="搜索跑道" ariaLabel="主路径跑道" className="w-32" />
          <MultiSelectFilter options={stands} value={filters.stands} onChange={stands => patch({ stands })}
            placeholder="全部机位" searchPlaceholder="搜索机位" ariaLabel="主路径机位" className="w-32" />
          <Input type="number" min={0} className="w-36" aria-label="最少参考架次" placeholder="最少参考架次"
            value={filters.minimum} onChange={event => patch({ minimum: event.target.value })} />
          <Button variant="ghost" size="sm" onClick={() => patch(defaults)}>重置</Button>
        </FilterRow>
        <FilterRow>
          <Button size="sm" variant="outline" disabled={!selected.length}
            onClick={() => stems.add(selected)}>加入地图 {selected.length || ''}</Button>
          <Button size="sm" variant="outline" disabled={!filtered.length}
            onClick={() => stems.start(selected.length ? selected : filtered)}>巡检{selected.length ? '所选' : '筛选结果'}</Button>
          <Button size="sm" variant="outline" disabled={!filtered.length}
            onClick={() => stems.add(filtered, true)}>显示全部筛选结果 {filtered.length}</Button>
          {checked.size > 0 && <Button size="sm" variant="ghost" onClick={() => setChecked(new Set())}>取消选择</Button>}
        </FilterRow>
      </FilterBar>
      <DataTableContainer loading={stems.loading}>
        {!stems.loading && !rows.length ? <Empty><EmptyDescription>
          {stems.failed ? '主路径加载失败' : !stems.available ? '参考库不可用' : '无匹配主路径'}
        </EmptyDescription></Empty> :
        <Table actionSlots={2}>
          <TableHeader><TableRow>
            <TableHead kind="selection"><Checkbox aria-label="全选本页主路径"
              checked={!!rows.length && rows.every(item => checked.has(item.stem_id))}
              onCheckedChange={value => check(rows, value === true)} /></TableHead>
            <TableHead kind="identifier">主路径</TableHead><TableHead>方向</TableHead><TableHead kind="identifier">跑道</TableHead>
            {columns.map((key, i) => <SortableTableHead key={key} kind="numeric" label={labels[i]}
              active={(sort.sortBy ?? 'reference_count') === key} direction={sort.sortDir}
              onToggle={() => { setSort(previous => cycleTableSort({ ...previous, sortBy: previous.sortBy ?? 'reference_count' }, key)); setPage(1); }} />)}
            <TableActionHead>操作</TableActionHead>
          </TableRow></TableHeader>
          <TableBody>{rows.map(item => {
            const id = item.stem_id;
            const slot = slots.get(id);
            return <TableRow key={id} data-stem-id={id} data-current={stems.current?.stem_id === id}
              className="group workbench-state-item" onClick={event => {
                if (!(event.target as HTMLElement).closest('button,input,[role="checkbox"]')) stems.inspect(item);
              }}>
              <TableCell kind="selection"><Checkbox aria-label={'选择主路径 ' + id}
                checked={checked.has(id)} onCheckedChange={value => check([item], value === true)} /></TableCell>
              <TableCell kind="identifier">
                {slot !== undefined && <span className="mr-2 inline-block size-2 rounded-full"
                  style={{ backgroundColor: stemColor(slot) }} />}
                <span title={id} className="inline-block max-w-24 @[780px]/workbench-table:max-w-none truncate align-middle">{id}</span>
              </TableCell>
              <TableCell>{MOVEMENT_LABELS[item.movement]}</TableCell><TableCell kind="identifier">{item.runway_ref}</TableCell>
              <SubviewCountCell count={item.reference_count} label="参考航班" onOpen={() => showStemDetail({ id, view: 'flights' })} />
              <SubviewCountCell count={item.routeCount} label="关联完整路径" onOpen={() => showStemDetail({ id, view: 'routes' })} />
              <TableCell kind="numeric">{item.standCount}</TableCell>
              <TableCell kind="numeric">{Math.round(item.total_length_m)}</TableCell>
              <TableActionCell><TableActions>
                <IconActionButton inline active={slot !== undefined} label={slot === undefined ? '加入地图' : '移出地图'}
                  onClick={() => slot === undefined ? stems.add([item]) : stems.remove(id)}>
                  {slot === undefined ? <PushPin /> : <PushPinSlash />}
                </IconActionButton>
                <IconActionButton inline label="定位" onClick={() => stems.inspect(item)}><Crosshair /></IconActionButton>
              </TableActions></TableActionCell>
            </TableRow>;
          })}</TableBody>
        </Table>}
      </DataTableContainer>
      <PaginationFooter>
        <TablePagination page={pages ? current : 0} totalPages={pages} totalItems={filtered.length} itemLabel="条主路径"
          pageSize={pageSize} onPageChange={setPage} onPageSizeChange={size => { setPageSize(size); setPage(1); }} />
      </PaginationFooter>
    </section>
  </TableSubview>;
}
