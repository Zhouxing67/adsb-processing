import { useEffect, useRef, useState } from 'react';
import { PushPinSlash } from '@phosphor-icons/react';
import { Button } from '@/components/ui/button';
import { PanelSection, SegmentedFilter, SegmentedFilterItem } from '@/components/ui/control-layout';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { InspectionStepper, MapRailFooter } from '@/components/ui/inspection-stepper';
import { ScrollArea } from '@/components/ui/scroll-area';
import { StatusBadge } from '@/components/ui/status-badge';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { stemColor, MOVEMENT_LABELS } from '@/domain/palette';
import type { Stems } from './StemWorkspace';

export function StemRail({ stems }: { stems: Stems }) {
  const { mapped, current, links, selectedLink, inspect } = stems;
  const [page, setPage] = useState(0);
  const selected = useRef<HTMLDivElement>(null);
  useEffect(() => { selected.current?.scrollIntoView({ block: 'nearest' }); }, [current]);
  const index = current ? mapped.indexOf(current) : -1;
  const size = 20;
  const last = Math.max(0, Math.ceil(mapped.length / size) - 1);
  const section = current ? Math.floor(index / size) : Math.min(page, last);
  const first = section * size;
  const change = (next: number) => { stems.showAll(); setPage(next); };
  return <>
    <PanelSection>
      <SegmentedFilter role="group" aria-label="主路径显示">
        <SegmentedFilterItem pressed={!links && !selectedLink} onClick={() => stems.toggleLinks(false)}>主段</SegmentedFilterItem>
        <SegmentedFilterItem pressed={links} onClick={() => stems.toggleLinks(true)}>含连接段</SegmentedFilterItem>
      </SegmentedFilter>
      {selectedLink && <span className="text-xs text-muted-foreground">当前连接段</span>}
      {stems.stale && <StatusBadge tone="warning" dot={false}>待重算</StatusBadge>}
    </PanelSection>
    <InspectionStepper total={mapped.length} currentIndex={index}
      hints={{ previous: '上一条', next: '下一条', exit: '显示全部' }}
      onPrev={() => inspect(mapped[index < 0 ? mapped.length - 1 : index - 1])}
      onNext={() => inspect(mapped[index + 1])} onShowAll={() => change(section)} />
    <ScrollArea key={section} className="min-h-0 flex-1">
      {!mapped.length && <Empty><EmptyDescription>
        {stems.loading ? '加载主路径…' : stems.failed ? '主路径加载失败' : !stems.available ? '参考库不可用' : '暂无主路径'}
      </EmptyDescription></Empty>}
      {mapped.slice(first, first + size).map((item, offset) =>
        <div key={item.stem_id} ref={current === item ? selected : undefined} data-current={current === item}
          className="workbench-state-item flex items-center gap-2 border-b border-border px-3 py-2">
          <span className="size-2 shrink-0 rounded-full" style={{ backgroundColor: stemColor(first + offset) }} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-2">
              <Button variant="ghost" size="xs" title={item.stem_id} onClick={() => inspect(item)}>
                {item.runway_ref} {MOVEMENT_LABELS[item.movement]}
              </Button>
              <span className="text-xs tabular-nums">{item.reference_count} 架次</span>
            </div>
            <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
              <span className="truncate font-mono" title={item.stem_id}>{item.stem_id}</span>
              <span className="shrink-0">{new Set(item.routes.map(r => r.stand_ref)).size} 机位</span>
              <span className="shrink-0">{item.routes.length} 条路径</span>
            </div>
          </div>
          <IconActionButton inline label="移出主路径" onClick={() => stems.remove(item.stem_id)}><PushPinSlash /></IconActionButton>
        </div>)}
    </ScrollArea>
    {last > 0 && <div className="flex items-center justify-between px-3 py-2">
      <Button variant="outline" size="sm" disabled={!section} onClick={() => change(section - 1)}>上一页</Button>
      <span className="text-xs">{section + 1} / {last + 1}</span>
      <Button variant="outline" size="sm" disabled={section >= last} onClick={() => change(section + 1)}>下一页</Button>
    </div>}
    <MapRailFooter disabled={!mapped.length} clearLabel="清空主路径" fitLabel="适配全部主路径"
      onClear={stems.clear} onFitAll={stems.fitAll} />
  </>;
}
