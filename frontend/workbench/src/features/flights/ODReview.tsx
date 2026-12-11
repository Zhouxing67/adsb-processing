import { surfaceBrowseActions } from '@/state/map/useSurfaceBrowseStore';
import { StatusBadge } from '@/components/ui/status-badge';
import { odStatusPresentation } from '@/domain/statusPresentation';
import { CheckSquare as Check } from '@phosphor-icons/react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import type { ODCandidate, ODReviewRequest } from '@/api/types';
import { Button } from '@/components/ui/button';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { flattenPathCoordinates } from '@/domain/edgeGeometryIndex';
import { OD_FIELD_LABELS, OD_REASON_LABELS } from '@/domain/palette';
import { mapActions } from '@/state/map/mapActions';
import { navigateTo } from '@/state/workbench/useNavigationStore';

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
    surfaceBrowseActions.focusFeature({ geometry: { type: 'Point', coordinates: point } });
    if (!splitView) navigateTo('map');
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
        <StatusBadge dot={false} tone={odStatusPresentation(c.state).tone}>{odStatusPresentation(c.state).label}</StatusBadge>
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

export function ODRowActions({ flightKey, candidates }: { flightKey: string; candidates: ODCandidate[] }) {
  const [open, setOpen] = useState(false);
  const refresh = useReviewRefresh();
  const pending = candidates.filter(candidate => candidate.state !== 'accepted' && candidate.state !== 'rejected');
  const review = useMutation({
    mutationFn: (candidate: ODCandidate) => api.reviewOD({
      action: 'accepted', bulk: false,
      targets: [{ flight_key: flightKey, field: candidate.field, token: candidate.token }],
    }),
    onSuccess: async result => {
      showStatus(result.updated ? '已采纳候选' : '候选已变化，请重新核对');
      setOpen(false);
      await refresh();
    },
    onError: error => showError(error.message),
  });
  return <Popover open={open} onOpenChange={setOpen}>
    <PopoverTrigger asChild>
      <IconActionButton inline label="采纳候选" tooltip="采纳候选" tone="success" busy={review.isPending} disabled={!pending.length} disabledReason={!pending.length ? '无待采纳候选' : undefined}>
        <Check className="h-3.5 w-3.5" />
      </IconActionButton>
    </PopoverTrigger>
    <PopoverContent align="end" className="w-56 space-y-2 ">
      <div className="text-xs font-semibold">采纳候选</div>
      {pending.map(candidate => <div key={candidate.field} className="flex items-center justify-between gap-2 text-xs">
        <span>{OD_FIELD_LABELS[candidate.field]} {candidate.value}</span>
        <Button size="xs" variant="outline" disabled={!candidate.can_accept || review.isPending}
          onClick={() => review.mutate(candidate)}>采纳{OD_FIELD_LABELS[candidate.field]}</Button>
      </div>)}
    </PopoverContent>
  </Popover>;
}

export function ODBulk({ selection, disabled = false, getSelected }: {
  selection: ReadonlySet<string>; disabled?: boolean; getSelected(): string[] | null;
}) {
  const refresh = useReviewRefresh();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [message, setMessage] = useState('');
  const task = useMutation({
    mutationFn: async (op: Field | Preview) => {
      setMessage('');
      const keys = getSelected();
      if (disabled || !keys?.length) throw new Error('选择尚未校验');
      if (typeof op === 'object') {
        const allowed = new Set(keys);
        const targets = op.targets.filter(target => allowed.has(target.flight_key));
        const count = targets.length;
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
      const targets: Target[] = [];
      for (let start = 0; start < keys.length; start += limit) {
        for (const [flight_key, candidates] of Object.entries(await api.previewOD(keys.slice(start, start + limit)))) {
          const candidate = candidates.find(item => item.field === op && item.state === 'ready');
          if (candidate) targets.push({ flight_key, field: op, token: candidate.token });
        }
      }
      if (targets.length) setPreview({ field: op, targets, count: keys.length });
      else setMessage('所选航班没有可批量采纳的候选。');
    },
  });
  return <div className="flex flex-wrap items-center gap-1.5 text-xs">
    {(['stand', 'runway'] as const).map(field => <Button key={field} size="sm" variant="outline"
      disabled={disabled || !selection.size || task.isPending} onClick={() => task.mutate(field)}>批量采纳{OD_FIELD_LABELS[field]}</Button>)}
    <span role="status">{task.isPending ? '处理中…' : message}</span>
    {task.error && <span role="alert" className="text-destructive">{task.error.message}</span>}
    <AlertDialog open={Boolean(preview)} onOpenChange={open => { if (!open) setPreview(null); }}>
      <AlertDialogContent>
        <AlertDialogHeader><AlertDialogTitle>批量采纳{preview && OD_FIELD_LABELS[preview.field]}</AlertDialogTitle>
          <AlertDialogDescription>所选 {preview?.count} 班中，{preview?.targets.length} 班符合条件。每班使用各自的候选值。</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter><AlertDialogCancel>取消</AlertDialogCancel>
          <AlertDialogAction disabled={disabled || !selection.size || task.isPending} onClick={() => preview && task.mutate(preview)}>确认采纳</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </div>;
}
