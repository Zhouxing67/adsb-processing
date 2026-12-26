import { useEffect } from 'react';
import { Button } from '@/components/ui/button';
import { ControlGroup, PanelSection, SegmentedFilter, SegmentedFilterItem } from '@/components/ui/control-layout';
import { setPathOverlay, type OverlayMode } from '@/state/routes/usePathOverlay';
import { usePathOverlayData } from './usePathOverlayData';

const modes = [['full', '完整路径'], ['stem', '主段'], ['link', '连接段'], ['shared', '共享主段']] as const;

export function PathOverlayControls({ graph, id, flight = false }: { graph: string; id: string; flight?: boolean }) {
  const { target, data, loading, error, overlays } = usePathOverlayData(graph);
  const active = target?.id === id && (target.mode === 'candidate') === flight ? target : null;
  useEffect(() => () => setPathOverlay(null), [graph, id, flight]);
  function choose(mode: OverlayMode | 'full') {
    setPathOverlay(mode === 'full' ? null : { graph, id, mode, junction: active?.junction ?? true });
  }
  return <PanelSection>
    <ControlGroup>
      {flight ? <Button variant="outline" size="sm" aria-pressed={!!active}
        onClick={() => choose(active ? 'full' : 'candidate')}>{active ? '退出对照' : '对照推断路径'}</Button>
        : <SegmentedFilter className="max-w-full flex-nowrap overflow-x-auto" role="group" aria-label="路径分段">
          {modes.map(([mode, label]) => {
            const selected = (active?.mode ?? 'full') === mode;
            return <SegmentedFilterItem key={mode} pressed={selected} aria-pressed={selected}
              onClick={() => choose(mode)}>{label}</SegmentedFilterItem>;
          })}
        </SegmentedFilter>}
      {active && (loading ? '加载路径…' : error ? '路径加载失败' : !data?.stem_id ?
        (flight ? '暂无已发布候选' : '暂无有效分段') : !overlays.length ? '无连接段' : <>
          <span className="text-xs text-muted-foreground">
            {flight ? '青色推断主段' : active.mode === 'link' ? '橙色连接段' : '蓝色主段'}
            {active.mode === 'shared' && ` 橙色连接段 ${Object.keys(data.links).length}`}
            {flight && (data.link_id ? ' 橙色连接段' : ' 仅主段')}
          </span>
          {data.junction_node && <Button size="sm" variant="ghost" aria-pressed={active.junction}
            title={data.junction?.join(', ')} onClick={() => setPathOverlay({ ...active, junction: !active.junction })}>
            {active.junction ? '隐藏接点' : '显示接点'} {data.junction_node}
          </Button>}
        </>)}
    </ControlGroup>
  </PanelSection>;
}
