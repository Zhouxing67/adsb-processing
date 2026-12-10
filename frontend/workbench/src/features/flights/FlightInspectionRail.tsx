import { useEffect, useRef } from 'react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { InspectionStepper } from '@/components/ui/inspection-stepper';
import { KeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { MATCH_STATUS_LABELS } from '@/domain/palette';
import { cn } from '@/lib/utils';
import type { FlightInspection } from './useFlightInspection';

/** A projection of the table's current page, never a list assembled from map layers. */
export function FlightInspectionRail({ inspection }: { inspection: FlightInspection }) {
  const refs = useRef(new Map<string, HTMLDivElement>());
  useEffect(() => {
    if (inspection.currentKey) refs.current.get(inspection.currentKey)?.scrollIntoView({ block: 'nearest' });
  }, [inspection.currentKey]);
  return <>
    <KeyboardShortcuts scope="inspection" enabled={inspection.active} bindings={[
      { key: 'ArrowUp', label: '上一条', onTrigger: () => inspection.step(-1) },
      { key: 'ArrowLeft', label: '上一条', onTrigger: () => inspection.step(-1) },
      { key: 'ArrowDown', label: '下一条', onTrigger: () => inspection.step(1) },
      { key: 'ArrowRight', label: '下一条', onTrigger: () => inspection.step(1) },
      { key: 'PageUp', label: '上一页', onTrigger: () => inspection.changePage(-1) },
      { key: 'PageDown', label: '下一页', onTrigger: () => inspection.changePage(1) },
      { key: 'Escape', label: '退出航班巡检', onTrigger: inspection.stop },
    ]} />
    <div className="flex items-center justify-between border-b border-border px-3 py-2 text-xs">
      <span>航班表格 第 {inspection.page} 页</span>
      <Button size="xs" variant="outline" onClick={inspection.stop}>退出巡检</Button>
    </div>
    <InspectionStepper total={inspection.rows.length} currentIndex={inspection.currentIndex}
      onPrev={() => inspection.step(-1)} onNext={() => inspection.step(1)} />
    {inspection.error && <Button variant="outline" size="sm" onClick={inspection.retry}>重新加载地图航班</Button>}
    <ScrollArea className="min-h-0 flex-1">
      {inspection.rows.length === 0 && <Empty><EmptyDescription>当前筛选无航班</EmptyDescription></Empty>}
      {inspection.rows.map(({ item, retained }, index) => <div key={item.flight_key}
        ref={element => { if (element) refs.current.set(item.flight_key, element); else refs.current.delete(item.flight_key); }}
        data-flight-key={item.flight_key} data-current={inspection.currentKey === item.flight_key}
        className={cn('border-b border-border px-2 py-1', inspection.currentKey === item.flight_key && 'bg-primary/10', retained && 'text-muted-foreground')}>
        <Button variant="ghost" size="sm" className="w-full justify-start gap-2" aria-pressed={inspection.currentKey === item.flight_key}
          disabled={inspection.loading} onClick={() => inspection.select(item.flight_key)}>
          <span className="font-mono text-xs">{index + 1}</span>
          <span>{item.flight_number || item.flight_id}</span>
          <Badge variant="outline">{MATCH_STATUS_LABELS[item.match.status] ?? item.match.status}</Badge>
        </Button>
      </div>)}
    </ScrollArea>
    <div className="flex justify-between border-t border-border p-2">
      <Button size="sm" variant="outline" disabled={inspection.loading || inspection.page <= 1} onClick={() => inspection.changePage(-1)}>上一页</Button>
      <Button size="sm" variant="outline" disabled={inspection.loading || inspection.page >= inspection.totalPages} onClick={() => inspection.changePage(1)}>下一页</Button>
    </div>
  </>;
}
