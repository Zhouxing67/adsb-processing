import { useRailInspection } from '@/features/map/useRailInspection';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { Eye, PushPin, PushPinSlash } from '@phosphor-icons/react';
import { Button } from '@/components/ui/button';
import { PanelSection, SegmentedFilter, SegmentedFilterItem } from '@/components/ui/control-layout';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { InspectionStepper, MapRailPaginationFooter } from '@/components/ui/inspection-stepper';
import { ScrollArea } from '@/components/ui/scroll-area';
import { StatusBadge } from '@/components/ui/status-badge';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { stemColor, MOVEMENT_LABELS } from '@/domain/palette';
import { inspectionHints } from '@/domain/shortcuts';
import type { Stems } from './StemWorkspace';

export function StemRail({ stems }: { stems: Stems }) {
  const { displayedItems, navigation, links, manualSet } = stems;
  const inspection = useRailInspection({
    sortedEntries: displayedItems.map(entry => [entry.item.stem_id, entry]),
    isolatedKey: navigation.isolatedKey, highlighted: stems.highlighted,
  });

  const { isolatedKey, currentKey, currentIndex, source } = navigation;
  const activeIndex = isolatedKey ? currentIndex : -1;

  return <>
    <PanelSection>
      <SegmentedFilter role="group" aria-label="主路径显示">
        <SegmentedFilterItem pressed={!links} onClick={() => stems.toggleLinks(false)}>主段</SegmentedFilterItem>
        <SegmentedFilterItem pressed={links} onClick={() => stems.toggleLinks(true)}>含连接段</SegmentedFilterItem>
      </SegmentedFilter>
      {stems.stale && <StatusBadge tone="warning" dot={false}>待重算</StatusBadge>}
    </PanelSection>
    <InspectionStepper
      total={displayedItems.length}
      currentIndex={activeIndex}
      hints={inspectionHints}
      onPrev={() => navigation.step(-1)}
      onNext={() => navigation.step(1)}
      onShowAll={stems.showAll}
    />
    <ScrollArea className="min-h-0 flex-1 bg-background/60">
      <div className="divide-y divide-border/60 px-2 py-1">
        {!displayedItems.length && (
          <Empty className="py-12">
            <EmptyDescription>
              {stems.loading ? '加载主路径…' : stems.failed ? '主路径加载失败' : !stems.available ? '参考库不可用' : '尚无地图展示主路径'}
            </EmptyDescription>
          </Empty>
        )}
        {displayedItems.map(({ item, slot }) => {
          const id = item.stem_id;
          const isolated = isolatedKey === id;
          const current = currentKey === id;
          const pinned = manualSet.has(id);
          return (
            <div
              key={id}
              ref={element => inspection.setItemRef(id, element)}
              data-highlighted={inspection.flashingKey === id}
              onMouseEnter={() => useMapLayerStore.getState().setHoveredTarget({ kind: 'route', key: id })}
              onMouseLeave={() => useMapLayerStore.getState().setHoveredTarget(null)}
              data-stem-id={id}
              data-current={current}
              className="workbench-list-item workbench-state-item group flex items-center gap-2 px-2 py-2"
            >
              <span className="size-2 shrink-0 rounded-full" style={{ backgroundColor: stemColor(slot) }} />
              <div className="min-w-0 flex-1">
                <div className="flex items-center justify-between gap-2">
                  <Button
                    variant="ghost"
                    size="xs"
                    className="h-auto px-0 py-0 text-xs font-medium"
                    title={id}
                    onClick={() => {
                      if (currentKey === id) navigation.focus(id);
                      navigation.select(id);
                    }}
                  >
                    {item.runway_ref} {MOVEMENT_LABELS[item.movement]}
                  </Button>
                  <Button size="xs" variant="ghost" disabled={!item.reference_count} title="参考航班"
                    onClick={() => stems.openDetail(id, 'flights')}>{item.reference_count} 架次</Button>
                </div>
                <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                  <span className="truncate font-mono" title={id}>{id}</span>
                  <span className="shrink-0">{new Set(item.routes.map(r => r.stand_ref)).size} 机位</span>
                  <Button size="xs" variant="ghost" disabled={!item.routes.length} title="关联完整路径"
                    onClick={() => stems.openDetail(id, 'routes')}>{item.routes.length} 条路径</Button>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-0.5">
                <IconActionButton
                  inline
                  variant="ghost"
                  size="icon-xs"
                  active={isolated}
                  reveal="rail"
                  label={isolated ? '恢复全部主路径' : `仅显示 ${id}`}
                  aria-pressed={isolated}
                  tooltip={isolated ? '显示全部' : '仅显示此项'}
                  onClick={() => isolated ? stems.showAll() : navigation.select(id)}
                >
                  <Eye className="h-3 w-3" />
                </IconActionButton>
                <IconActionButton
                  inline
                  variant="ghost"
                  size="icon-xs"
                  active={source === 'table' && pinned}
                  reveal="rail"
                  disabled={source === 'table' && pinned}
                  disabledReason={source === 'table' && pinned ? '已加入地图' : undefined}
                  label={source === 'table' ? (pinned ? '已加入地图' : '加入地图') : '移出主路径'}
                  onClick={() => source === 'table' ? stems.pin(item) : stems.remove(id)}
                >
                  {source === 'table' ? <PushPin className="h-3 w-3" /> : <PushPinSlash />}
                </IconActionButton>
              </div>
            </div>
          );
        })}
      </div>
    </ScrollArea>
    <MapRailPaginationFooter
      source={source}
      loading={navigation.loading}
      page={navigation.page}
      totalPages={navigation.totalPages}
      onChangePage={navigation.changePage}
      manualEmpty={!manualSet.size}
      fitLabel="适配全部主路径"
      clearLabel="清空主路径"
      onFitAll={stems.fitAll}
      onClear={stems.clear}
    />
  </>;
}
