import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { flightODOptions, flightQueryKeys } from '@/api/flightQueries';
import type { ODBackfillRequest, ODSnapshot } from '@/api/types';
import { Button } from '@/components/ui/button';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { shortcutHint } from '@/domain/shortcuts';
import { OD_FIELD_LABELS } from '@/domain/palette';
import { showError, showStatus } from '@/state/notifications/useStatusStore';

type Field = ODBackfillRequest['field'];
type Decode = (keys: string[]) => Promise<void>;
const labels = { ...OD_FIELD_LABELS, both: 'OD' };
const limit = 1000;

function changes(item: ODSnapshot, field: Field) {
  return Boolean((field !== 'runway' && item.decoded_stand && item.decoded_stand !== item.stand)
    || (field !== 'stand' && item.decoded_runway && item.decoded_runway !== item.runway));
}

function useBackfill() {
  const client = useQueryClient();
  return async ({ field, targets }: ODBackfillRequest) => {
    let updated = 0;
    try {
      for (let start = 0; start < targets.length; start += limit) {
        const result = await api.backfillOD({ field, targets: targets.slice(start, start + limit) });
        updated += result.updated;
      }
      return updated;
    } catch (error) {
      if (updated) throw new Error(`已回填 ${updated} 班，剩余批次请刷新核对`, { cause: error });
      throw error;
    } finally {
      await Promise.all([
        flightQueryKeys.catalogues(),
        flightQueryKeys.details(),
        flightQueryKeys.geometries(),
        flightQueryKeys.od(),
      ].map(queryKey => client.invalidateQueries({ queryKey })));
    }
  };
}

export function useTrajectoryOD(key: string | null, version: string | null | undefined, decode: Decode, blocked: boolean) {
  const query = useQuery({ ...flightODOptions(key ?? ''), enabled: Boolean(key) && !blocked });
  const item = query.data;
  const save = useBackfill();
  const busy = useRef(false);
  const task = useMutation({
    mutationFn: async (action: 'decode' | Field) => {
      if (!key) return;
      if (action === 'decode') return decode([key]);
      if (!item || item.flight_key !== key) return;
      const updated = await save({ field: action, targets: [{ flight_key: key, token: item.token }] });
      showStatus(updated ? `已回填 ${key} ${labels[action]}` : '数据已变化，请重新核对');
    },
    onError: error => showError(error.message),
    onSettled: () => { busy.current = false; },
  });
  const canDecode = Boolean(key) && !blocked && !task.isPending;
  const current = !query.isFetching && !query.isError && item?.match_updated_at && version
    && item.match_updated_at.replace(/Z$/, '+00:00') === version.replace(/Z$/, '+00:00');
  const canApply = (field: Field) => Boolean(canDecode && current && item && changes(item, field));
  function run(action: 'decode' | Field) {
    if (busy.current || (action === 'decode' ? !canDecode : !canApply(action))) return;
    busy.current = true;
    task.mutate(action);
  }
  return { item, current, canDecode, canApply, decode: () => run('decode'), apply: run,
    error: query.isError, retry: query.refetch };
}

export function ODPanel({ od }: { od: ReturnType<typeof useTrajectoryOD> }) {
  return <div className="shrink-0 space-y-1 border-b border-border px-2 py-1.5 text-xs">
    <div className="flex gap-1">
      <Button className="flex-1" size="sm" variant="outline" disabled={!od.canDecode} onClick={od.decode}>{shortcutHint('decode')}</Button>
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

type Preview = { keys: string[]; request?: ODBackfillRequest };

export function ODBulk({ selectedCount, disabled = false, getSelected, decode }: {
  selectedCount: number; disabled?: boolean; getSelected(): string[] | null; decode: Decode;
}) {
  const save = useBackfill();
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [message, setMessage] = useState('');
  const task = useMutation({
    mutationFn: async (op: Field | 'decode' | Preview) => {
      setOpen(false);
      setMessage('');
      const keys = getSelected();
      if (disabled || !keys?.length) throw new Error('选择尚未校验');
      if (typeof op === 'object') {
        setPreview(null);
        const allowed = new Set(keys);
        if (op.keys.length !== allowed.size || op.keys.some(key => !allowed.has(key))) throw new Error('选择已变化，请重新确认');
        if (!op.request) return decode(keys);
        const updated = await save(op.request);
        setMessage(`已回填 ${updated} 班，跳过 ${keys.length - updated} 班`);
        return;
      }
      if (op === 'decode') return setPreview({ keys });
      const targets: ODBackfillRequest['targets'] = [];
      for (let start = 0; start < keys.length; start += limit) {
        const items = await api.previewOD(keys.slice(start, start + limit));
        for (const item of items) {
          if (changes(item, op)) targets.push({ flight_key: item.flight_key, token: item.token });
        }
      }
      if (targets.length) setPreview({ keys, request: { field: op, targets } });
      else setMessage('没有可回填的标签');
    },
  });
  const blocked = disabled || !selectedCount || task.isPending;
  return <div className="flex flex-wrap items-center gap-1.5 text-xs">
    <Button size="sm" variant="outline" disabled={blocked} onClick={() => task.mutate('decode')}>轨迹解码</Button>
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
          <AlertDialogTitle>{preview?.request ? `批量回填${labels[preview.request.field]}` : '批量轨迹解码'}</AlertDialogTitle>
          <AlertDialogDescription>{preview?.request
            ? `所选 ${preview.keys.length} 班，按各自路径回填 ${preview.request.targets.length} 班。已有标签将被覆盖，无法撤销。`
            : `将替换所选 ${preview?.keys.length} 班的匹配结果，保留当前标签。`}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter><AlertDialogCancel>取消</AlertDialogCancel>
          <AlertDialogAction disabled={blocked} onClick={() => preview && task.mutate(preview)}>
            {preview?.request ? '确认回填' : '确认解码'}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </div>;
}
