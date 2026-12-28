import { isComposingKey } from '@/lib/keyboard';
import { StatusBadge } from '@/components/ui/status-badge';
import { routeStatusPresentation } from '@/domain/statusPresentation';
import { useState } from 'react';
import type { RouteItem } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { InlineEditTrigger, PopoverFooter } from '@/components/ui/workbench-shell';
import { ROUTE_STATUS_LABELS as statusLabels } from '@/domain/palette';
import { STATUS_ORDER } from './RouteFilterBar';


export function RouteStatusRadioGroup({
  value,
  onValueChange,
  allowKeep = false,
  disabled = false,
}: {
  value: string;
  onValueChange(value: string): void;
  allowKeep?: boolean;
  disabled?: boolean;
}) {
  return (
    <RadioGroup value={value} onValueChange={onValueChange} disabled={disabled} className="gap-1">
      {allowKeep && (
        <Label className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal hover:bg-accent">
          <RadioGroupItem value="__keep__" />
          <span>保持状态</span>
        </Label>
      )}
      {STATUS_ORDER.map(status => (
        <Label
          key={status}
          className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal hover:bg-accent"
        >
          <RadioGroupItem value={status} />
          <span>{statusLabels[status]}</span>
        </Label>
      ))}
    </RadioGroup>
  );
}

interface RouteReviewCellProps {
  item: RouteItem;
  saving: boolean;
  disabled?: boolean;
  onSave(routeId: string, status: string, note?: string | null): Promise<boolean>;
}

export function RouteStatusCell({ item, saving, disabled = false, onSave }: RouteReviewCellProps) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(item.status);

  return (
    <Popover
      open={open}
      onOpenChange={next => {
        if (disabled) return;
        if (next) setDraft(item.status);
        setOpen(next);
      }}
    >
      <PopoverTrigger asChild>
        <InlineEditTrigger disabled={disabled} aria-label={`编辑路径 ${item.route_id} 状态`} className="border-b-0">
          <StatusBadge tone={routeStatusPresentation(item.status).tone}>
            {routeStatusPresentation(item.status).label}
          </StatusBadge>
        </InlineEditTrigger>
      </PopoverTrigger>
      {open && (
        <PopoverContent align="start" className="w-48 space-y-3 ">
          <div className="text-xs font-semibold text-foreground">修改状态</div>
          <RouteStatusRadioGroup value={draft} onValueChange={setDraft} />
          <PopoverFooter>
            <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button
              variant="default"
              size="sm"
              disabled={saving}
              onClick={async () => {
                if (await onSave(item.route_id, draft)) setOpen(false);
              }}
            >
              保存
            </Button>
          </PopoverFooter>
        </PopoverContent>
      )}
    </Popover>
  );
}

export function RouteNoteCell({ item, saving, disabled = false, onSave }: RouteReviewCellProps) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(item.note ?? '');

  const commit = async () => {
    if (saving || disabled) return;
    if (await onSave(item.route_id, item.status, draft.trim() || null)) setOpen(false);
  };

  return (
    <Popover
      open={open}
      onOpenChange={next => {
        if (disabled) return;
        if (next) setDraft(item.note ?? '');
        setOpen(next);
      }}
    >
      <PopoverTrigger asChild>
        <InlineEditTrigger
          disabled={disabled}
          className="max-w-full justify-start"
          aria-label={`编辑路径 ${item.route_id} 备注`}
        >
          <span className="truncate">{item.note || '—'}</span>
        </InlineEditTrigger>
      </PopoverTrigger>
      {open && (
        <PopoverContent align="start" className="w-64 space-y-3 ">
          <div className="text-xs font-semibold text-foreground">编辑备注</div>
          <Input
            placeholder="备注"
            value={draft}
            onChange={event => setDraft(event.target.value)}
            onKeyDown={event => {
              if (isComposingKey(event.nativeEvent)) return;
              if (event.key === 'Enter') void commit();
            }}
          />
          <PopoverFooter>
            <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button variant="default" size="sm" disabled={saving} onClick={() => void commit()}>
              保存
            </Button>
          </PopoverFooter>
        </PopoverContent>
      )}
    </Popover>
  );
}
