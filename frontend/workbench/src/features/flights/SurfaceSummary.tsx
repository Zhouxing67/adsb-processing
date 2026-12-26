import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { flightSurfaceOptions } from '@/api/flightQueries';
import { useWorkbenchGraph } from '@/api/useWorkbenchQueries';
import { Button } from '@/components/ui/button';
import { FilterRow } from '@/components/ui/control-layout';
import { StatusBadge } from '@/components/ui/status-badge';
import { inferencePresentation, matchStatusPresentation, timingSources, timingTiers } from '@/domain/statusPresentation';

function duration(seconds: number | null) {
  if (seconds == null) return '—';
  const value = Math.round(seconds);
  return `${Math.floor(value / 60)} 分 ${value % 60} 秒`;
}

interface Props {
  flightKey: string;
  movement: string;
  status: string;
  editing: boolean;
}

export function SurfaceSummary({ flightKey, movement, status, editing }: Props) {
  const [expanded, setExpanded] = useState(false);
  const { graphId, error } = useWorkbenchGraph();
  const summary = useQuery({ ...flightSurfaceOptions(flightKey, graphId ?? '', false),
    enabled: !!graphId && !editing });
  const paths = useQuery({ ...flightSurfaceOptions(flightKey, graphId ?? '', true),
    enabled: !!graphId && !editing && expanded });
  const timing = summary.data?.timing;
  const labels = movement === 'arrival' ? ['落地', '脱离跑道', '上轮挡'] : ['撤轮挡', '进入跑道', '起飞'];
  const times = timing?.events.map(event => event.time ? new Date(event.time).toISOString() : null) ?? [];
  const crossDay = new Set(times.filter(Boolean).map(time => time?.slice(0, 10))).size > 1;
  const match = matchStatusPresentation(status);
  const { physical, candidate } = paths.data ?? {};
  if (editing) return <FilterRow>观测编辑中</FilterRow>;
  return <>
    <FilterRow>
      <StatusBadge tone={match.tone}>物理匹配 {match.label}</StatusBadge>
      {error || summary.isError ? <span>地面时刻加载失败</span>
        : summary.isFetching || summary.isPending ? <span>加载地面时刻…</span>
        : !timing ? <span>暂无有效时刻</span> : <>
          <span className="text-muted-foreground">UTC</span>
          {timing.events.map((event, index) => (
            <span key={labels[index]} className="inline-flex flex-wrap items-center gap-1">
              {labels[index]}
              <time className="font-mono" dateTime={event.time ?? undefined}>
                {times[index]?.slice(crossDay ? 0 : 11, 19).replace('T', ' ') ?? '—'}
              </time>
              {expanded && event.source && <span className="text-muted-foreground">{timingSources[event.source] ?? event.source}</span>}
            </span>
          ))}
          <span>滑行 {duration(timing.taxi_seconds)}</span>
          <StatusBadge dot={false}>{timingTiers[timing.tier] ?? timing.tier}</StatusBadge>
        </>}
      <Button variant="ghost" size="sm" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {expanded ? '收起地面详情' : '地面详情'}
      </Button>
    </FilterRow>
    {expanded && <FilterRow>
      {error || paths.isError ? <span>路径加载失败</span>
        : paths.isFetching || paths.isPending ? <span>加载路径…</span> : <>
          {physical && <span className="break-all">物理路径 {physical.route_id}
            {physical.stem_id && <> 主段 {physical.stem_id}</>}
            {physical.link_id && <> 连接段 {physical.link_id}</>}</span>}
          {candidate ? <>
            <StatusBadge>路径库推断</StatusBadge>
            <span>{inferencePresentation[candidate.inference_method]} {inferencePresentation[candidate.confidence_grade]}</span>
            <span className="break-all">{candidate.route_id ? `完整路径 ${candidate.route_id}` : '仅主段'}
              主段 {candidate.stem_id}{candidate.link_id && <> 连接段 {candidate.link_id}</>}</span>
          </> : <span>暂无已发布候选</span>}
        </>}
    </FilterRow>}
  </>;
}
