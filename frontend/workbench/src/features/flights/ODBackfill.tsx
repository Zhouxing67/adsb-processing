import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { flightODOptions, invalidateAfterFlightFieldUpdate } from '@/api/flightQueries';
import type { ODBackfillRequest, ODSnapshot } from '@/api/types';
import { Button } from '@/components/ui/button';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { shortcutHint } from '@/domain/shortcuts';
import { OD_FIELD_LABELS } from '@/domain/palette';
import { showError, showStatus } from '@/state/notifications/useStatusStore';

type Field = ODBackfillRequest['field'];
const labels = { ...OD_FIELD_LABELS, both: 'OD' };
const limit = 1000;

interface BackfillTotals {
  updated: number;
  preserved: number;
  invalidated: number;
  skipped: number;
}

function changes(item: ODSnapshot, field: Field) {
  return Boolean((field !== 'runway' && item.decoded_stand && item.decoded_stand !== item.stand)
    || (field !== 'stand' && item.decoded_runway && item.decoded_runway !== item.runway));
}

function formatBackfillSummary(totals: BackfillTotals, totalSelected: number) {
  const skipped = totalSelected - totals.updated;
  const base = `已回填 ${totals.updated} 班，保留匹配 ${totals.preserved} 班，待重新匹配 ${totals.invalidated} 班`;
  return skipped > 0 ? `${base}，跳过 ${skipped} 班` : base;
}

function useBackfill() {
  const client = useQueryClient();
  return async ({ field, targets }: ODBackfillRequest, invalidatedKeySet: ReadonlySet<string>) => {
    const totals: BackfillTotals = { updated: 0, preserved: 0, invalidated: 0, skipped: 0 };
    const submittedKeys: string[] = [];
    try {
      for (let start = 0; start < targets.length; start += limit) {
        const chunk = targets.slice(start, start + limit);
        const result = await api.backfillOD({ field, targets: chunk });
        totals.updated += result.updated;
        totals.preserved += result.preserved;
        totals.invalidated += result.invalidated;
        totals.skipped += result.skipped;
        if (result.updated > 0) submittedKeys.push(...chunk.map(item => item.flight_key));
      }
      return totals;
    } catch (error) {
      if (totals.updated) {
        throw new Error(
          `已回填 ${totals.updated} 班，保留匹配 ${totals.preserved} 班，待重新匹配 ${totals.invalidated} 班，剩余批次请刷新核对`,
          { cause: error },
        );
      }
      throw error;
    } finally {
      if (submittedKeys.length) {
        const invalidatedMatchKeys = totals.invalidated > 0
          ? submittedKeys.filter(key => invalidatedKeySet.has(key))
          : [];
        await invalidateAfterFlightFieldUpdate(client, submittedKeys, { invalidatedMatchKeys });
      }
    }
  };
}

export function useTrajectoryOD(key: string | null, version: string | null | undefined, blocked: boolean) {
  const query = useQuery({ ...flightODOptions(key ?? ''), enabled: Boolean(key) && !blocked });
  const item = query.data;
  const save = useBackfill();
  const busy = useRef(false);
  const task = useMutation({
    mutationFn: async (action: Field) => {
      if (!key) return;
      if (!item || item.flight_key !== key) return;
      const invalidatedSet = new Set(item.preserves_match ? [] : [key]);
      const outcome = await save({ field: action, targets: [{ flight_key: key, token: item.token }] }, invalidatedSet);
      if (!outcome.updated) showStatus('数据已变化，请重新核对');
      else if (outcome.invalidated > 0) showStatus(`已回填 ${key} ${labels[action]}，原匹配已失效`);
      else showStatus(`已回填 ${key} ${labels[action]}`);
    },
    onError: error => showError(error.message),
    onSettled: () => { busy.current = false; },
  });
  const ready = Boolean(key) && !blocked && !task.isPending;
  const current = !query.isFetching && !query.isError && item?.match_updated_at && version
    && item.match_updated_at.replace(/Z$/, '+00:00') === version.replace(/Z$/, '+00:00');
  const canApply = (field: Field) => Boolean(ready && current && item && changes(item, field));
  function run(action: Field) {
    if (busy.current || !canApply(action)) return;
    busy.current = true;
    task.mutate(action);
  }
  return { item, current, canApply, apply: run,
    error: query.isError, retry: query.refetch };
}

export function ODPanel({ od }: { od: ReturnType<typeof useTrajectoryOD> }) {
  return <div className="shrink-0 space-y-1 border-b border-border px-2 py-1.5 text-xs">
    <div className="flex gap-1">
      <Button className="flex-1" size="sm" disabled={!od.canApply('both')} onClick={() => od.apply('both')}>{shortcutHint('backfill')}</Button>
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

type Preview = { keys: string[]; request: ODBackfillRequest; invalidatedKeys: string[] };

export function ODBulk({ selectedCount, disabled = false, getSelected }: {
  selectedCount: number; disabled?: boolean; getSelected(): string[] | null;
}) {
  const save = useBackfill();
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
        const outcome = await save(op.request, new Set(op.invalidatedKeys));
        setMessage(formatBackfillSummary(outcome, keys.length));
        return;
      }
      const targets: ODBackfillRequest['targets'] = [];
      const invalidatedKeys: string[] = [];
      for (let start = 0; start < keys.length; start += limit) {
        const items = await api.previewOD(keys.slice(start, start + limit));
        for (const item of items) {
          if (changes(item, op)) {
            targets.push({ flight_key: item.flight_key, token: item.token });
            if (!item.preserves_match) invalidatedKeys.push(item.flight_key);
          }
        }
      }
      if (targets.length) setPreview({ keys, request: { field: op, targets }, invalidatedKeys });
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
            preview.invalidatedKeys.length > 0
              ? `所选 ${preview.keys.length} 班，将回填 ${preview.request.targets.length} 班，其中 ${preview.invalidatedKeys.length} 班原匹配将失效。已有标签将被覆盖，无法撤销。`
              : `所选 ${preview.keys.length} 班，将回填 ${preview.request.targets.length} 班，原匹配将保留。已有标签将被覆盖，无法撤销。`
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
