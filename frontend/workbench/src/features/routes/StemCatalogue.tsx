import { MapBatchConfirmDialog } from '@/features/map/MapBatchConfirmDialog';
import { useMapBatchLoader } from '@/features/map/useMapBatchLoader';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { useState } from 'react';
import { ArrowsClockwise, Crosshair, PushPin, PushPinSlash } from '@phosphor-icons/react';
import type { StemItem } from '@/api/types';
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
import { setStemMode, useStemMode } from '@/state/routes/useStemMode';
import { STEM_FILTER_DEFAULTS, STEM_SORT_COLUMNS, type Stems } from './StemWorkspace';
import { StemDetailPanel } from './StemDetailPanel';

export function RouteModes() {
  const active = useStemMode(state => state.active);
  return <SegmentedFilter role="group" aria-label="路径库模式">
    <SegmentedFilterItem pressed={!active} onClick={() => setStemMode(false)}>完整路径</SegmentedFilterItem>
    <SegmentedFilterItem pressed={active} onClick={() => setStemMode(true)}>主路径</SegmentedFilterItem>
  </SegmentedFilter>;
}

const labels = ['参考架次', '完整路径', '覆盖机位', '长度 (m)'];

export function StemCatalogue({ stems }: { stems: Stems }) {
  const { filters, setFilters, pageSize, setPage, setPageSize, sort, setSort } = stems.tableMemory;
  const detail = useStemMode(state => state.detail);
  const [checked, setChecked] = useState(new Set<string>());
  const { filtered, pageRows: rows, totalPages: pages, currentPage: current, runways, stands } = stems;
  const selected = filtered.filter(item => checked.has(item.stem_id));
  const slots = new Map(stems.displayedItems.map(entry => [entry.item.stem_id, entry.slot]));

  function patch(next: Partial<typeof STEM_FILTER_DEFAULTS>) {
    setFilters({ ...filters, ...next });
    setPage(1);
    setChecked(new Set());
  }
  function check(group: StemItem[], value: boolean) {
    const next = new Set(checked);
    group.forEach(item => value ? next.add(item.stem_id) : next.delete(item.stem_id));
    setChecked(next);
  }
  const batch = useMapBatchLoader<StemItem, string>({
    domain: 'routes', unitLabel: '主路径',
    fetchBatch: async items => items.map(({ stem_id }) => ({ key: stem_id, value: stem_id })),
    onCommitAdd: entries => stems.append(entries.map(entry => entry.key)),
  });
  const pending = rows.filter(item => !stems.manualSet.has(item.stem_id));
  useCatalogueShortcuts('stems', {
    canAppendPage: !detail && !stems.loading && !batch.confirmDialog && !batch.addingProgress && !!pending.length,
    appendPageToMap: () => batch.addItems(pending),
    page: current, setPage, loading: stems.loading || !!detail,
  }, pages);
  return <TableSubview detail={stems.parent && detail && <StemDetailPanel key={detail + stems.parent.stem_id}
    item={stems.parent} detail={detail} stems={stems} />}>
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
          <Button variant="ghost" size="sm" onClick={() => patch(STEM_FILTER_DEFAULTS)}>重置</Button>
        </FilterRow>
        <FilterRow>
          <Button size="sm" variant="outline" disabled={!selected.length}
            onClick={() => stems.add(selected)}>加入地图 {selected.length || ''}</Button>
          <Button size="sm" variant="outline" disabled={!filtered.length}
            onClick={() => selected.length ? stems.add(selected, true) : stems.startTableInspection()}>
            巡检{selected.length ? '所选' : '筛选结果'}
          </Button>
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
            {STEM_SORT_COLUMNS.map((key, i) => <SortableTableHead key={key} kind="numeric" label={labels[i]}
              active={(sort.sortBy ?? 'reference_count') === key} direction={sort.sortDir}
              onToggle={() => { setSort(previous => cycleTableSort({ ...previous, sortBy: previous.sortBy ?? 'reference_count' }, key)); setPage(1); }} />)}
            <TableActionHead>操作</TableActionHead>
          </TableRow></TableHeader>
          <TableBody>{rows.map(item => {
            const id = item.stem_id;
            const slot = slots.get(id);
            const pinned = stems.manualSet.has(id);
            return <TableRow key={id} data-stem-id={id}
              onMouseEnter={() => useMapLayerStore.getState().setHoveredTarget({ kind: 'route', key: id })}
              onMouseLeave={() => useMapLayerStore.getState().setHoveredTarget(null)} data-current={stems.navigation.currentKey === id}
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
              <SubviewCountCell count={item.reference_count} label="参考航班" onOpen={() => stems.openDetail(id, 'flights')} />
              <SubviewCountCell count={item.routeCount} label="关联完整路径" onOpen={() => stems.openDetail(id, 'routes')} />
              <TableCell kind="numeric">{item.standCount}</TableCell>
              <TableCell kind="numeric">{Math.round(item.total_length_m)}</TableCell>
              <TableActionCell><TableActions>
                <IconActionButton inline active={pinned} label={pinned ? '移出地图' : '加入地图'}
                  onClick={() => pinned ? stems.remove(id) : stems.add([item])}>
                  {pinned ? <PushPinSlash /> : <PushPin />}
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
      <MapBatchConfirmDialog dialog={batch.confirmDialog} onClose={batch.dismissConfirm} />
    </section>
  </TableSubview>;
}
