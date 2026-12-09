import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import type { ODCandidate, ODReviewRequest } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { flattenPathCoordinates } from '@/domain/edgeGeometryIndex';
import { OD_FIELD_LABELS, OD_REASON_LABELS, OD_STATE_LABELS } from '@/domain/palette';
import { mapActions } from '@/state/map/mapActions';
import { setObservationLocation } from '@/state/map/useObservationStore';

type Target = ODReviewRequest['targets'][number];
type Field = ODCandidate['field'];
type Preview = { field: Field; targets: Target[]; count: number };
const limit = 1000;

function useReviewRefresh() {
  const client = useQueryClient();
  return () => Promise.all([
    client.invalidateQueries({ queryKey: flightQueryKeys.catalogues() }),
    client.invalidateQueries({ queryKey: flightQueryKeys.details() }),
  ]);
}

export function ODDetail({ flightKey, movement, candidates, splitView }: {
  flightKey: string; movement: string; candidates: ODCandidate[]; splitView: boolean;
}) {
  const client = useQueryClient();
  const refresh = useReviewRefresh();
  const review = useMutation({ mutationFn: api.reviewOD, onSuccess: refresh });
  const locate = useMutation({ mutationFn: async (field: Field) => {
    const geometry = await client.fetchQuery(flightGeometryOptions(flightKey));
    const lines = flattenPathCoordinates(geometry.path);
    const start = (movement === 'departure') === (field === 'stand');
    const point = start ? lines[0]?.[0] : lines.at(-1)?.at(-1);
    if (!point) throw new Error('未找到路径端点');
    mapActions.setFlight({ key: flightKey, value: {
      label: geometry.flight_id, pathVisible: true, trajectoryVisible: true,
    } });
    setObservationLocation({ value: [point[1], point[0]], preserveView: splitView });
  } });
  if (!candidates.length) return null;
  const error = review.error || locate.error;
  return <div className="space-y-1 px-3 py-1">
    {candidates.map(c => {
      const decide = (action: ODReviewRequest['action']) => review.mutate({
        action, bulk: false, targets: [{ flight_key: flightKey, field: c.field, token: c.token }],
      });
      const decided = c.state === 'accepted' || c.state === 'rejected';
      return <div key={c.field} className="flex flex-wrap items-center gap-2 text-xs">
        <span>{OD_FIELD_LABELS[c.field]}候选 {c.value}</span>
        <Badge variant="secondary">{OD_STATE_LABELS[c.state]}</Badge>
        {c.reason && <span className="text-muted-foreground">{OD_REASON_LABELS[c.reason] ?? c.reason}</span>}
        <Button size="xs" variant="ghost" onClick={() => locate.mutate(c.field)}>定位端点</Button>
        {!decided && <>
          <Button size="xs" variant="outline" disabled={review.isPending || !c.can_accept}
            onClick={() => decide('accepted')}>采纳</Button>
          <Button size="xs" variant="ghost" disabled={review.isPending} onClick={() => decide('rejected')}>驳回</Button>
        </>}
        {(decided || c.state === 'recheck') && <Button size="xs" variant="ghost" disabled={review.isPending}
          onClick={() => decide('undo')}>撤销决定</Button>}
      </div>;
    })}
    {error && <p role="alert" className="text-xs text-destructive">{error.message}</p>}
    {Boolean(review.data?.skipped) && <p role="status">候选已变化，请重新核对。</p>}
  </div>;
}

function csvCell(value: string | null) {
  let text = value ?? '';
  if (/^[=+@\-\t\r]/.test(text)) text = "'" + text;
  return '"' + text.replaceAll('"', '""') + '"';
}

export function ODBulk({ selection }: { selection: ReadonlySet<string> }) {
  const refresh = useReviewRefresh();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [message, setMessage] = useState('');
  const task = useMutation({
    mutationFn: async (op: Field | Preview | 'export') => {
      setMessage('');
      if (typeof op === 'object') {
        const { targets, count } = op;
        setPreview(null);
        let updated = 0;
        try {
          for (let start = 0; start < targets.length; start += limit) {
            const result = await api.reviewOD({ action: 'accepted', bulk: true, targets: targets.slice(start, start + limit) });
            updated += result.updated;
          }
          setMessage(`已采纳 ${updated} 班，跳过 ${count - updated} 班`);
        } catch (error) {
          setMessage(`已确认采纳 ${updated} 班，请刷新核对剩余航班。`);
          throw error;
        } finally { await refresh(); }
        return;
      }
      const keys = [...selection];
      const targets: Target[] = [];
      const lines = ['航班键,机位,跑道'];
      for (let start = 0; start < keys.length; start += limit) {
        const batch = keys.slice(start, start + limit);
        if (op === 'export') {
          for (const row of await api.exportOD(batch)) {
            lines.push([row.flight_key, row.effective_stand, row.effective_runway].map(csvCell).join(','));
          }
        } else {
          for (const [flight_key, candidates] of Object.entries(await api.previewOD(batch))) {
            const c = candidates.find(item => item.field === op && item.state === 'ready');
            if (c) targets.push({ flight_key, field: op, token: c.token });
          }
        }
      }
      if (op === 'export') {
        const url = URL.createObjectURL(new Blob(['\uFEFF', lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = '航班OD.csv';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } else if (targets.length) setPreview({ field: op, targets, count: keys.length });
      else setMessage('所选航班没有可批量采纳的候选。');
    },
  });
  if (!selection.size && !message && !preview) return null;
  return <div className="flex flex-wrap items-center gap-2 px-3 py-1 text-xs">
    {(['stand', 'runway'] as const).map(field => <Button key={field} size="xs" variant="outline"
      disabled={!selection.size || task.isPending} onClick={() => task.mutate(field)}>采纳{OD_FIELD_LABELS[field]}</Button>)}
    <Button size="xs" variant="ghost" disabled={!selection.size || task.isPending} onClick={() => task.mutate('export')}>导出 OD</Button>
    <span role="status">{task.isPending ? '处理中…' : message}</span>
    {task.error && <span role="alert" className="text-destructive">{task.error.message}</span>}
    <AlertDialog open={Boolean(preview)} onOpenChange={open => { if (!open) setPreview(null); }}>
      <AlertDialogContent>
        <AlertDialogHeader><AlertDialogTitle>批量采纳{preview && OD_FIELD_LABELS[preview.field]}</AlertDialogTitle>
          <AlertDialogDescription>所选 {preview?.count} 班中，{preview?.targets.length} 班符合条件。每班使用各自的候选值。</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter><AlertDialogCancel>取消</AlertDialogCancel>
          <AlertDialogAction onClick={() => preview && task.mutate(preview)}>确认采纳</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </div>;
}
