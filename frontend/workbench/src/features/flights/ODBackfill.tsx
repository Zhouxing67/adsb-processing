import { useState } from 'react';
import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { flightODOptions, flightQueryKeys } from '@/api/flightQueries';
import type { ODBackfillRequest, ODSnapshot } from '@/api/types';
import { Button } from '@/components/ui/button';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { OD_FIELD_LABELS } from '@/domain/palette';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import {
  OD_BACKFILL_BATCH_LIMIT,
  executeODBackfill,
  type ODBackfillExecutionOutcome,
} from './odBackfillProcess';

type Field = ODBackfillRequest['field'];
const labels = { ...OD_FIELD_LABELS, both: 'OD' };

function changes(item: ODSnapshot, field: Field) {
  return Boolean((field !== 'runway' && item.decoded_stand && item.decoded_stand !== item.stand)
    || (field !== 'stand' && item.decoded_runway && item.decoded_runway !== item.runway));
}

function formatBackfillSummary(outcome: ODBackfillExecutionOutcome, totalSelected: number) {
  const skipped = totalSelected - outcome.updated;
  const base = `已回填 ${outcome.updated} 架次，保留匹配 ${outcome.preserved} 架次，待重新匹配 ${outcome.invalidated} 架次`;
  const summary = skipped > 0 ? `${base}，跳过 ${skipped} 架次` : base;
  return outcome.refreshError ? `${summary}，刷新失败，请手动刷新` : summary;
}

function useTrajectoryOD(key: string, version: string | null | undefined, blocked: boolean) {
  const client = useQueryClient();
  const query = useQuery({ ...flightODOptions(key), enabled: !blocked });
  const item = query.data;
  const mutationKey = flightQueryKeys.od();
  const saving = useIsMutating({ mutationKey }) > 0;
  const task = useMutation({
    mutationKey,
    mutationFn: async (action: Field) => {
      if (!item || item.flight_key !== key) return;
      const outcome = await executeODBackfill(client, {
        field: action,
        targets: [{ flight_key: key, token: item.token }],
      });
      if (!outcome.updated) showStatus('数据已变化，请重新核对');
      else if (outcome.invalidated > 0) showStatus(`已回填 ${key} ${labels[action]}，原匹配已失效`);
      else showStatus(`已回填 ${key} ${labels[action]}`);
      if (outcome.refreshError) {
        showError(outcome.updated ? '标签已写入，界面刷新失败' : '数据已变化，重新读取失败');
      }
    },
    onError: error => showError(error.message),
  });
  const ready = !blocked && !saving;
  const current = !query.isFetching && !query.isError && item?.match_updated_at && version
    && item.match_updated_at.replace(/Z$/, '+00:00') === version.replace(/Z$/, '+00:00');
  const canApply = (field: Field) => Boolean(ready && current && item && changes(item, field));
  function run(action: Field) {
    if (!canApply(action) || client.isMutating({ mutationKey })) return;
    task.mutate(action);
  }
  return { item, current, canApply, apply: run,
    error: query.isError, retry: query.refetch };
}

export function ODPanel({ flightKey, version, blocked }: {
  flightKey: string; version: string | null | undefined; blocked: boolean;
}) {
  const od = useTrajectoryOD(flightKey, version, blocked);
  return <div className="shrink-0 space-y-1 border-b border-border px-2 py-1.5 text-xs">
    <div className="flex gap-1">
      <Button className="flex-1" size="sm" disabled={!od.canApply('both')} onClick={() => od.apply('both')}>回填 OD</Button>
    </div>
    {od.error ? <Button variant="ghost" size="sm" onClick={() => void od.retry()}>重新读取 OD</Button> :
      <div className="grid grid-cols-4 items-center text-center tabular-nums">
        <span /><span className="text-muted-foreground">当前</span><span className="text-muted-foreground">解码</span><span />
        {(['stand', 'runway'] as const).map(field => <div key={field} className="contents">
          <span>{labels[field]}</span><span>{od.item?.[field] || '—'}</span>
          <span className={od.canApply(field) ? 'text-accent-amber' : ''}>
            {od.current && od.item?.[`decoded_${field}`] || '—'}
          </span>
          <Button variant="ghost" size="sm" aria-label={`回填${labels[field]}`}
            disabled={!od.canApply(field)} onClick={() => od.apply(field)}>回填</Button>
        </div>)}
      </div>}
  </div>;
}

type Preview = { keys: string[]; request: ODBackfillRequest; estimatedInvalidatedCount: number };

export function ODBulk({ selectedCount, disabled = false, getSelected }: {
  selectedCount: number; disabled?: boolean; getSelected(): string[] | null;
}) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [message, setMessage] = useState('');
  const task = useMutation({
    mutationFn: async (op: Field | Preview) => {
      setOpen(false);
      setMessage('');
      const keys = getSelected();
      if (disabled || !keys?.length) throw new Error('选择尚未校验');
      if (typeof op === 'object') {
        setPreview(null);
        const allowed = new Set(keys);
        if (op.keys.length !== allowed.size || op.keys.some(key => !allowed.has(key))) throw new Error('选择已变化，请重新确认');
        const outcome = await executeODBackfill(client, op.request);
        setMessage(formatBackfillSummary(outcome, keys.length));
        return;
      }
      const targets: ODBackfillRequest['targets'] = [];
      let estimatedInvalidatedCount = 0;
      for (let start = 0; start < keys.length; start += OD_BACKFILL_BATCH_LIMIT) {
        const items = await api.previewOD(keys.slice(start, start + OD_BACKFILL_BATCH_LIMIT), op);
        for (const item of items) {
          if (changes(item, op)) {
            targets.push({ flight_key: item.flight_key, token: item.token });
            if (!item.preserves_match) estimatedInvalidatedCount += 1;
          }
        }
      }
      if (targets.length) setPreview({ keys, request: { field: op, targets }, estimatedInvalidatedCount });
      else setMessage('没有可回填的标签');
    },
  });
  const blocked = disabled || !selectedCount || task.isPending;
  return <div className="flex flex-wrap items-center gap-1.5 text-xs">
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild><Button size="sm" variant="outline" disabled={blocked}>批量回填</Button></PopoverTrigger>
      <PopoverContent className="grid w-36 gap-1">
        {(['both', 'stand', 'runway'] as const).map(field => <Button key={field} variant="ghost" size="sm"
          disabled={blocked} onClick={() => task.mutate(field)}>批量回填{labels[field]}</Button>)}
      </PopoverContent>
    </Popover>
    <span role="status">{task.isPending ? '处理中…' : message}</span>
    {task.error && <span role="alert" className="text-destructive">{task.error.message}</span>}
    <AlertDialog open={Boolean(preview)} onOpenChange={next => { if (!next) setPreview(null); }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{preview && `批量回填${labels[preview.request.field]}`}</AlertDialogTitle>
          <AlertDialogDescription>{preview && (
            preview.estimatedInvalidatedCount > 0
              ? `所选 ${preview.keys.length} 架次，将回填 ${preview.request.targets.length} 架次，其中 ${preview.estimatedInvalidatedCount} 架次原匹配将失效。已有标签将被覆盖，无法撤销。`
              : `所选 ${preview.keys.length} 架次，将回填 ${preview.request.targets.length} 架次，原匹配将保留。已有标签将被覆盖，无法撤销。`
          )}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter><AlertDialogCancel>取消</AlertDialogCancel>
          <AlertDialogAction disabled={blocked} onClick={() => preview && task.mutate(preview)}>
            确认回填
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </div>;
}
