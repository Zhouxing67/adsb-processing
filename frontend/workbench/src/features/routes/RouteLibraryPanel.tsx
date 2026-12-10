import { InspectionSourceSwitch } from '@/components/ui/inspection-stepper';
import type { RouteTableInspection } from './useRouteTableInspection';
import { useRouteAnomalies } from '@/state/routes/useRouteAnomalies';
import type { RouteItem } from '@/api/types';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { TableActionHead, TableActionCell, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import {
  DataTableContainer,
  IconActionButton,
  PaginationFooter,
  SortableTableHead,
  TablePagination,
  ViewHeader,
} from '@/components/ui/workbench-shell';
import { formatRouteOd } from '@/domain/features';
import { MapBatchConfirmDialog } from '@/features/map/MapBatchConfirmDialog';
import { ChartBar as BarChart3, Crosshair, Funnel as Filter, GitMerge, MinusCircle as MapPinOff, MapPinPlus, ShieldWarning as ShieldAlert } from '@phosphor-icons/react';
import { memo, useEffect, useRef, useState } from 'react';
import { RouteBulkBar } from './RouteBulkBar';
import { ClearGraphRoutesButton } from './ClearGraphRoutesButton';
import { RouteFilterBar } from './RouteFilterBar';
import { RouteNoteCell, RouteStatusCell } from './RouteReviewCells';
import type { useRouteLibraryController } from './useRouteLibraryController';

interface RouteLibraryPanelProps {
  inspection?: RouteTableInspection;
  controller: ReturnType<typeof useRouteLibraryController>;
}

function FilterSameOdPopover({
  item,
  onSelect,
}: {
  item: RouteItem;
  onSelect(granularity: 'runway' | 'runway_interface'): void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <IconActionButton
          reveal={open ? undefined : 'table'}
          variant={open ? 'secondary' : 'ghost'}
          label="筛选同 OD"
          tooltip="筛选同 OD"
        >
          <Filter className="h-3.5 w-3.5" />
        </IconActionButton>
      </PopoverTrigger>
      {open && (
        <PopoverContent align="end" className="w-56 p-1">
          <div className="grid gap-0.5">
            {item.runway_ref && (
              <Button
                variant="ghost"
                size="sm"
                className="h-7 justify-between gap-2 px-2 text-xs font-normal"
                onClick={() => {
                  onSelect('runway');
                  setOpen(false);
                }}
              >
                <span>按跑道</span>
                <span className="truncate font-mono text-[11px] text-muted-foreground">
                  {formatRouteOd(item)}
                </span>
              </Button>
            )}
            {item.runway_interface_node && (
              <Button
                variant="ghost"
                size="sm"
                className="h-7 justify-between gap-2 px-2 text-xs font-normal"
                onClick={() => {
                  onSelect('runway_interface');
                  setOpen(false);
                }}
              >
                <span>按跑道口</span>
                <span className="truncate font-mono text-[11px] text-muted-foreground">
                  {item.runway_interface_node}
                </span>
              </Button>
            )}
          </div>
        </PopoverContent>
      )}
    </Popover>
  );
}

export const RouteLibraryPanel = memo(function RouteLibraryPanel({ controller: ctrl, inspection }: RouteLibraryPanelProps) {
  const routeAnomalyResult = useRouteAnomalies().data;
  const anomaliesOpen = useRouteInspectionStore(store => store.anomaliesOpen);
  const coverageOpen = useRouteInspectionStore(store => store.coverageOpen);
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
  const { mapRoutes, data, loading, batch, sort } = ctrl;
  const tableRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!inspection?.currentRouteId) return;
    Array.from(tableRef.current?.querySelectorAll<HTMLElement>('tr[data-route-id]') ?? [])
      .find(row => row.dataset.routeId === inspection.currentRouteId)?.scrollIntoView({ block: 'nearest' });
  }, [inspection?.currentRouteId]);
  const anomalyCount = routeAnomalyResult?.anomalous_count ?? 0;

  return (
    <section ref={tableRef} data-shortcut-context="routes"
      className="main-view route-library-panel absolute inset-0 flex h-full w-full min-h-0 min-w-0 flex-col overflow-hidden bg-background"
    >
      <ViewHeader>
        <h2 className="m-0 text-[15px] font-semibold text-foreground">路径库</h2>
        {data && (
          <div className="flex items-center gap-1.5">
            <ClearGraphRoutesButton key={data.current_graph_id} graphId={data.current_graph_id}
              disabled={loading || Boolean(batch.addingProgress) || Boolean(batch.confirmDialog) || Boolean(ctrl.busyRouteId) || ctrl.savingReview || ctrl.batchSavingReview || ctrl.detectingAnomalies}
              onCleared={() => { batch.clearSelection(); ctrl.setPage(1); }} />
            {inspection && <InspectionSourceSwitch source={inspection.source} label="路径数据源" onTable={() => inspection.start()} onManual={inspection.stop} />}
            {ctrl.displayRows.some(row => row.retained) && <Button size="xs" variant="ghost" onClick={ctrl.clearRetained}>清除暂留</Button>}
            {anomalyCount > 0 && (
              <Button
                variant={anomaliesOpen ? 'secondary' : 'outline'}
                size="sm"
                onClick={() =>
                  routeInspectionActions.setPanel({ panel: 'anomaliesOpen', value: !anomaliesOpen })
                }
              >
                <ShieldAlert className="h-3.5 w-3.5 text-accent-amber" />
                <span className="tabular-nums">异常（{anomalyCount}）</span>
              </Button>
            )}
            <Button
              variant={coverageOpen ? 'secondary' : 'outline'}
              size="sm"
              onClick={() =>
                routeInspectionActions.setPanel({ panel: 'coverageOpen', value: !coverageOpen })
              }
            >
              <BarChart3 className="h-3.5 w-3.5" />
              <span>覆盖率</span>
            </Button>
          </div>
        )}
      </ViewHeader>

      <RouteFilterBar
        draft={ctrl.draft}
        filters={ctrl.filters}
        data={data}
        standClusters={ctrl.standClusters}
        totalAllStatuses={ctrl.totalAllStatuses}
        loading={loading}
        error={ctrl.error}
        onDraftChange={ctrl.setDraft}
        onImmediatePatch={ctrl.applyImmediatePatch}
        onApply={ctrl.applyFilters}
        onReset={ctrl.resetFilters}
        onRefresh={() => {
          void ctrl.invalidateRoutes();
        }}
      />

      {data && (
        <RouteBulkBar
          selectionBlocked={ctrl.selectionBlocked}
          selectedCount={batch.selectedRouteIds.size}
          selectedOnMapCount={batch.selectedOnMapCount}
          selectablePageCount={batch.selectablePageItems.length}
          totalFilteredCount={data.total}
          allPageSelected={batch.allPageSelected}
          allResultsChecked={ctrl.allResultsChecked}
          addingProgress={batch.addingProgress}
          detectingAnomalies={ctrl.detectingAnomalies}
          batchSavingReview={ctrl.batchSavingReview}
          onTogglePage={batch.toggleSelectPage}
          onToggleAllResults={checked => void ctrl.toggleAllResults(checked)}
          onClearSelection={batch.clearSelection}
          onAddSelectedToMap={ctrl.addSelectedToMap}
          onRemoveSelectedFromMap={ctrl.removeSelectedFromMap}
          onCancelAddToMap={batch.cancelAddToMap}
          onDetectSelectedAnomalies={() => void ctrl.detectSelectedAnomalies()}
          onBatchReview={ctrl.applyBatchReview}
        />
      )}

      <DataTableContainer loading={loading}>
        {!loading && data && ctrl.displayRows.length === 0 ? (
          <Empty className="py-16">
            <EmptyDescription>当前筛选条件下暂无路径记录</EmptyDescription>
          </Empty>
        ) : (
          <Table className="min-w-[720px]">
            <TableHeader>
              <TableRow className="bg-muted hover:bg-muted">
                <TableHead className="w-9">
                  <Checkbox
                    aria-label="全选本页路径"
                    disabled={batch.selectablePageItems.length === 0}
                    checked={batch.selectablePageItems.length > 0 && batch.allPageSelected}
                    onCheckedChange={batch.toggleSelectPage}
                  />
                </TableHead>
                <TableHead>OD</TableHead>
                <SortableTableHead
                  label="长度"
                  active={sort.sortBy === 'total_length_m'}
                  direction={sort.sortDir}
                  disabled={loading}
                  onToggle={() => ctrl.toggleSort('total_length_m')}
                />
                <SortableTableHead
                  label="边数"
                  active={sort.sortBy === 'edge_count'}
                  direction={sort.sortDir}
                  disabled={loading}
                  onToggle={() => ctrl.toggleSort('edge_count')}
                />
                <SortableTableHead
                  label="架次"
                  active={sort.sortBy === 'flight_count'}
                  direction={sort.sortDir}
                  disabled={loading}
                  onToggle={() => ctrl.toggleSort('flight_count')}
                />
                <TableHead>状态</TableHead>
                <TableHead>备注</TableHead>
                <TableActionHead>操作</TableActionHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {ctrl.displayRows.map(({ item, retained, retentionLabel }) => {
                const onMap = mapRoutes.has(item.route_id);
                const checked = !retained && batch.selectedRouteIds.has(item.route_id);
                const busy = ctrl.busyRouteId === item.route_id || batch.addingProgress !== null;
                return (
                  <TableRow
                    key={item.route_id}
                    data-route-id={item.route_id}
                    data-current={inspection && inspection.currentRouteId === item.route_id}
                    onClick={event => {
                      if (inspection && !(event.target as HTMLElement).closest('button,input,a,[role="checkbox"],[role="combobox"]')) {
                        if (inspection.source === 'table') inspection.select(item.route_id); else inspection.start(item.route_id);
                      }
                    }}
                    data-state={onMap || checked ? 'selected' : undefined}
                    className={inspection && inspection.currentRouteId === item.route_id ? "group bg-primary/10" : retained ? "group text-muted-foreground" : "group"}
                  >
                    <TableCell>
                      <Checkbox
                        aria-label={`选择路径 ${formatRouteOd(item)}`}
                        disabled={retained || !item.matches_current_graph}
                        checked={checked}
                        onCheckedChange={next => batch.toggleSelectRoute(item, next === true)}
                      />
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-1.5">
                        <Tooltip>
                          <TooltipTrigger asChild>
                            <Button
                              variant="ghost"
                              size="xs"
                              className="h-auto px-0 py-0 font-mono text-xs font-medium text-foreground hover:bg-transparent hover:text-primary"
                              onClick={() => ctrl.copyRouteId(item.route_id)}
                            >
                              {formatRouteOd(item)}
                            </Button>
                          </TooltipTrigger>
                          <TooltipContent side="right" className="font-mono text-[11px]">
                            点击复制 {item.route_id}
                          </TooltipContent>
                        </Tooltip>
                        <Button
                          variant="ghost"
                          size="xs"
                          className="h-5 gap-1 px-1.5 font-mono text-[11px] font-normal text-muted-foreground/80 hover:text-foreground"
                          aria-label={`筛选跑道口 ${item.runway_interface_node}`}
                          onClick={() => ctrl.applyImmediatePatch({ runwayInterfaceNodes: [item.runway_interface_node] })}
                        >
                          <GitMerge className="h-3 w-3 shrink-0 opacity-60" aria-hidden="true" />
                          <span>{item.runway_interface_node}</span>
                        </Button>
                        {retained && <Badge variant="outline">{retentionLabel}</Badge>}
                        {ctrl.anomalousIdSet.has(item.route_id) && (
                          <Badge dot variant="warning" className="h-5 px-1.5 text-[11px]">
                            异常
                          </Badge>
                        )}
                        {!item.matches_current_graph && (
                          <Badge dot variant="warning" className="h-5 px-1.5 text-[11px]">
                            旧图
                          </Badge>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="font-mono text-xs tabular-nums text-foreground">
                      {Math.round(item.total_length_m)} m
                    </TableCell>
                    <TableCell className="font-mono text-xs tabular-nums text-muted-foreground">{item.edge_count}</TableCell>
                    <TableCell className="font-mono text-xs tabular-nums text-foreground">
                      {(item.flight_count ?? 0) > 0 ? (
                        <Button
                          variant={inspectedRouteId === item.route_id ? 'secondary' : 'ghost'}
                          size="xs"
                          className="h-6 px-1.5 font-mono text-xs font-medium tabular-nums text-primary hover:text-primary"
                          title="查看支撑该路径的航班并叠加原始轨迹"
                          onClick={() => ctrl.openRouteFlights(item.route_id)}
                        >
                          {item.flight_count}
                        </Button>
                      ) : (
                        <span className="px-1.5 text-muted-foreground">0</span>
                      )}
                    </TableCell>
                    <TableCell>
                      <RouteStatusCell
                        item={item}
                        saving={ctrl.savingReview}
                        onSave={ctrl.applyReview}
                      />
                    </TableCell>
                    <TableCell className="max-w-[220px]">
                      <RouteNoteCell
                        item={item}
                        saving={ctrl.savingReview}
                        onSave={ctrl.applyReview}
                      />
                    </TableCell>
                    <TableActionCell>
                      <div className="flex items-center gap-0.5">
                        {inspection && <IconActionButton label="巡检此路径" reveal="table" onClick={() => inspection.start(item.route_id)}><Crosshair className="h-3.5 w-3.5" /></IconActionButton>}
                        <IconActionButton
                          variant={onMap ? 'secondary' : 'ghost'}
                          reveal={!onMap ? 'table' : undefined}
                          className={onMap ? 'text-primary hover:text-primary' : undefined}
                          disabled={busy || !item.matches_current_graph}
                          label={onMap ? '移出地图' : '加入地图'}
                          tooltip={
                            !item.matches_current_graph
                              ? '路径所属图版本与当前图不一致'
                              : onMap
                                ? '移出地图'
                                : '加入地图'
                          }
                          onClick={() => void ctrl.toggleOnMap(item, false)}
                        >
                          {onMap ? <MapPinOff className="h-3.5 w-3.5" /> : <MapPinPlus className="h-3.5 w-3.5" />}
                        </IconActionButton>
                        <IconActionButton
                          reveal="table"
                          disabled={busy || !item.matches_current_graph}
                          label="定位"
                          tooltip="在地图中定位"
                          onClick={() => void ctrl.toggleOnMap(item, true)}
                        >
                          <Crosshair className="h-3.5 w-3.5" />
                        </IconActionButton>
                        <FilterSameOdPopover
                          item={item}
                          onSelect={granularity => ctrl.filterSameOd(item, granularity)}
                        />
                      </div>
                    </TableActionCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </DataTableContainer>

      <PaginationFooter>
        <TablePagination
          page={data?.page ?? 0}
          totalPages={data?.total_pages ?? 0}
          totalItems={data?.total ?? 0}
          itemLabel="条路径"
          pageSize={ctrl.pageSize}
          disabled={loading}
          onPageChange={ctrl.setPage}
          onPageSizeChange={nextSize => {
            ctrl.setPageSize(nextSize);
            ctrl.setPage(1);
          }}
        />
      </PaginationFooter>

      <MapBatchConfirmDialog dialog={batch.confirmDialog} onClose={batch.dismissConfirm} />
    </section>
  );
});
