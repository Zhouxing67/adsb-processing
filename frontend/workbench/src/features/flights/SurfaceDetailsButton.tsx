import { useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { ArrowLeft, ClipboardText, PushPin, X } from '@phosphor-icons/react';
import { useQuery } from '@tanstack/react-query';
import { flightSurfaceOptions } from '@/api/flightQueries';
import { useWorkbenchGraph } from '@/api/useWorkbenchQueries';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { StatusBadge } from '@/components/ui/status-badge';
import { MOVEMENT_LABELS } from '@/domain/palette';
import {
  inferencePresentation,
  matchStatusPresentation,
  referenceReason,
  standCandidateSources,
  timingSources,
  timingTiers,
  towStatuses,
  trackRoles,
  unpairedReasons,
} from '@/domain/statusPresentation';
import { useMapEntries } from '@/features/map/useMapEntries';

interface Props {
  flightKey: string;
  movement: string;
  label: string;
  status: string;
  disabled?: boolean;
}

interface ActiveFlight {
  flightKey: string;
  movement: string;
  label: string;
  status?: string;
}

function movementFromKey(flightKey: string): string {
  const prefix = flightKey.split(':', 1)[0];
  return prefix === 'arrival' || prefix === 'departure' ? prefix : 'unknown';
}

export function SurfaceDetailsButton(props: Props) {
  const [open, setOpen] = useState(false);
  const [history, setHistory] = useState<ActiveFlight[]>([]);
  const trigger = useRef<HTMLButtonElement>(null);
  const current: ActiveFlight = history[history.length - 1] ?? {
    flightKey: props.flightKey,
    movement: props.movement,
    label: props.label,
    status: props.status,
  };
  function openDialog() {
    setHistory([{
      flightKey: props.flightKey,
      movement: props.movement,
      label: props.label,
      status: props.status,
    }]);
    setOpen(true);
  }
  function close() {
    setOpen(false);
    setHistory([]);
    requestAnimationFrame(() => trigger.current?.focus({ preventScroll: true }));
  }
  function openPeer(flightKey: string, label: string) {
    setHistory(previous => [
      ...previous,
      { flightKey, movement: movementFromKey(flightKey), label },
    ]);
  }
  function goBack() {
    setHistory(previous => (previous.length > 1 ? previous.slice(0, -1) : previous));
  }
  return <>
    <IconActionButton inline ref={trigger} label="地面详情" aria-haspopup="dialog"
      disabled={props.disabled} onClick={openDialog}><ClipboardText /></IconActionButton>
    {open && createPortal(
      <div onClick={event => event.stopPropagation()}>
        <Dialog open label="地面详情" onDismiss={close} className="w-[min(460px,94vw)]">
          <div className="flex max-h-[86dvh] flex-col">
            <header className="flex items-center gap-2 border-b border-border px-5 py-3">
              {history.length > 1 && (
                <IconActionButton label="返回上一班" onClick={goBack}>
                  <ArrowLeft />
                </IconActionButton>
              )}
              <h2 className="shrink-0 text-base font-semibold">地面详情</h2>
              <span className="truncate font-mono text-sm" title={current.label}>{current.label}</span>
              <span className="shrink-0 text-sm text-muted-foreground">{MOVEMENT_LABELS[current.movement]}</span>
              <IconActionButton className="ml-auto" label="关闭地面详情" onClick={close}><X /></IconActionButton>
            </header>
            <div className="overflow-y-auto px-5 text-sm">
              <SurfaceDetails
                flight={current}
                onOpenPeer={openPeer}
                onClose={close}
              />
            </div>
          </div>
        </Dialog>
      </div>, document.body)}
  </>;
}

function duration(seconds: number | null) {
  if (seconds == null) return '—';
  const value = Math.round(seconds);
  return Math.floor(value / 60) + ' 分 ' + value % 60 + ' 秒';
}

function Group({ title, meta, children }: { title: string; meta?: string; children: ReactNode }) {
  return <section aria-label={title} className="border-b border-border py-4 last:border-0">
    <div className="mb-2 flex items-baseline justify-between">
      <h3 className="font-semibold">{title}</h3>
      {meta && <span className="text-xs tabular-nums text-muted-foreground">{meta}</span>}
    </div>
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2">{children}</dl>
  </section>;
}

function Field({ name, children }: { name: string; children: ReactNode }) {
  return <>
    <dt className="text-muted-foreground">{name}</dt>
    <dd className="min-w-0 break-words text-right tabular-nums">{children}</dd>
  </>;
}

function PathFields({ path }: { path: { route_id: string | null; stem_id: string | null; link_id: string | null } }) {
  return <>
    {path.route_id && <Field name="完整路径"><code className="select-all">{path.route_id}</code></Field>}
    {path.stem_id && <Field name="主段"><code className="select-all">{path.stem_id}</code></Field>}
    {path.link_id && <Field name="连接段"><code className="select-all">{path.link_id}</code></Field>}
  </>;
}

function PeerFlightAction({
  label,
  flightKey,
  onOpen,
  onCompare,
  comparing,
}: {
  label: string;
  flightKey: string | null | undefined;
  onOpen(flightKey: string, label: string): void;
  onCompare(flightKey: string, label: string): void;
  comparing: boolean;
}) {
  if (!flightKey) return <span className="font-mono">{label}</span>;
  return (
    <span className="inline-flex items-center justify-end gap-1">
      <Button
        variant="link"
        size="xs"
        className="h-auto p-0 font-mono text-sm"
        onClick={() => onOpen(flightKey, label)}
      >
        {label}
      </Button>
      <IconActionButton
        inline
        size="icon-xs"
        label="同屏对比"
        tooltip="加入地图对比"
        busy={comparing}
        onClick={() => onCompare(flightKey, label)}
      >
        <PushPin />
      </IconActionButton>
    </span>
  );
}

function SurfaceDetails({
  flight,
  onOpenPeer,
  onClose,
}: {
  flight: ActiveFlight;
  onOpenPeer(flightKey: string, label: string): void;
  onClose(): void;
}) {
  const { graphId, error } = useWorkbenchGraph();
  const { pinFlight } = useMapEntries('surface-details');
  const [comparingKey, setComparingKey] = useState<string | null>(null);
  const query = useQuery({ ...flightSurfaceOptions(flight.flightKey, graphId ?? ''), enabled: !!graphId });
  if (error || query.isError) return <p role="alert" className="py-4">地面详情加载失败</p>;
  if (!query.data) return <p role="status" className="py-4">加载地面详情…</p>;
  const { stale, timing, physical, candidate, relations, reference_reasons, inference_reason } = query.data;
  const labels = flight.movement === 'arrival' ? ['落地', '脱离跑道', '上轮挡'] : ['撤轮挡', '进入跑道', '起飞'];
  const times = timing?.events.map(event => event.time ? new Date(event.time).toISOString() : null) ?? [];
  const crossDay = new Set(times.filter(Boolean).map(time => time?.slice(0, 10))).size > 1;
  const match = flight.status
    ? matchStatusPresentation(flight.status)
    : physical
      ? matchStatusPresentation('success')
      : { label: '无物理路径', tone: 'neutral' as const };

  async function handleCompare(peerKey: string, peerLabel: string) {
    setComparingKey(peerKey);
    try {
      await Promise.all([
        pinFlight(flight.flightKey, flight.label),
        pinFlight(peerKey, peerLabel),
      ]);
      onClose();
    } finally {
      setComparingKey(null);
    }
  }

  return <>
    {stale && <div className="flex justify-end pt-3">
      <StatusBadge tone="warning" dot={false}>待重算</StatusBadge>
    </div>}
    <Group title="地面时刻" meta={timing ? [!crossDay && times.find(Boolean)?.slice(0, 10), 'UTC'].filter(Boolean).join(' ') : undefined}>
      {timing ? <>
        {timing.events.map((event, index) => (
          <Field name={labels[index]} key={labels[index]}>
            {event.source && <span className="mr-3 text-xs text-muted-foreground">{timingSources[event.source] ?? event.source}</span>}
            <time className="font-mono" dateTime={event.time ?? undefined}>
              {times[index]?.slice(crossDay ? 0 : 11, 19).replace('T', ' ') ?? '—'}
            </time>
          </Field>
        ))}
        <Field name="跑道占用">{duration(timing.runway_seconds)}</Field>
        <Field name="地面滑行">{duration(timing.taxi_seconds)}</Field>
        <Field name="样本等级">{timingTiers[timing.tier] ?? timing.tier}</Field>
      </> : <Field name="时刻">暂无有效时刻</Field>}
    </Group>
    <Group title="路径匹配">
      <Field name="物理匹配"><StatusBadge tone={match.tone}>{match.label}</StatusBadge></Field>
      {physical && <PathFields path={physical} />}
      {reference_reasons !== null && reference_reasons !== undefined && (
        <Field name="参考资格">{referenceReason(reference_reasons)}</Field>
      )}
      {!candidate && (
        <Field name="路径推断">{inference_reason ? `未发布（${inference_reason}）` : '暂无已发布候选'}</Field>
      )}
    </Group>
    {candidate && <Group title="路径库推断">
      <Field name="推断方法">{inferencePresentation[candidate.inference_method]}</Field>
      <Field name="置信度">{inferencePresentation[candidate.confidence_grade]}</Field>
      {!candidate.route_id && <Field name="推断范围">仅主段</Field>}
      <PathFields path={candidate} />
    </Group>}
    <Group title="过站与轨迹">
      <Field name="配对航班">
        {relations?.paired_flight ? (
          <PeerFlightAction
            label={relations.paired_flight}
            flightKey={relations.paired_flight_key}
            onOpen={onOpenPeer}
            onCompare={(key, label) => void handleCompare(key, label)}
            comparing={comparingKey === relations.paired_flight_key}
          />
        ) : (relations ? '未配对' : '未评估')}
      </Field>
      {!relations?.paired_flight && relations?.unpaired_reason && (
        <Field name="未配对原因">{unpairedReasons[relations.unpaired_reason] ?? relations.unpaired_reason}</Field>
      )}
      {relations?.paired_flight && <>
        {relations.dwell_min != null ? (
          <Field name="轮挡间隔">{duration(relations.dwell_min * 60)}</Field>
        ) : relations.event_gap_min != null ? (
          <Field name="报送间隔">{duration(relations.event_gap_min * 60)}</Field>
        ) : (
          <Field name="轮挡间隔">—</Field>
        )}
        <Field name="进出港机位">{relations.arrival_stand || '—'} → {relations.departure_stand || '—'}</Field>
      </>}
      {relations?.stand_candidate && (
        <Field name="过站机位候选">
          <code className="select-all">{relations.stand_candidate}</code>
          {relations.stand_source && (
            <span className="ml-2 text-xs text-muted-foreground">
              {standCandidateSources[relations.stand_source] ?? relations.stand_source}
            </span>
          )}
        </Field>
      )}
      <Field name="拖拽判断">{relations?.tow_status ? towStatuses[relations.tow_status] : '未评估'}</Field>
      {relations?.tow_confidence && <Field name="拖拽置信度">{inferencePresentation[relations.tow_confidence]}</Field>}
      <Field name="共轨识别">{relations ? trackRoles[relations.track_role] : '未评估'}</Field>
      {relations?.shared_flight && (
        <Field name="共轨航班">
          <PeerFlightAction
            label={relations.shared_flight}
            flightKey={relations.shared_flight_key}
            onOpen={onOpenPeer}
            onCompare={(key, label) => void handleCompare(key, label)}
            comparing={comparingKey === relations.shared_flight_key}
          />
        </Field>
      )}
    </Group>
  </>;
}
