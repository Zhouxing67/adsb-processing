import { useState, type KeyboardEvent, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { shortcutHint } from '@/domain/shortcuts';
import { RoadHorizon } from '@phosphor-icons/react';
import { flightODOptions } from '@/api/flightQueries';
import type { FlightItem } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { IconActionButton, InlineEditTrigger, PopoverFooter } from '@/components/ui/workbench-shell';
import { runwayFieldUpdate } from './flightFieldUpdates';
import { useFlightFieldUpdateProcess } from './useFlightFieldUpdateProcess';

function RunwayOptionList({
  value,
  runwayOptions,
  currentValue,
  onSelect,
  children,
}: {
  value: string;
  runwayOptions: string[];
  currentValue?: string | null;
  onSelect(next: string): void;
  children?: ReactNode;
}) {
  const showCurrentOutsideGraph = Boolean(currentValue && !runwayOptions.includes(currentValue));
  return (
    <ScrollArea className="max-h-52 rounded-md border border-border bg-muted/40 p-1">
      <RadioGroup value={value} onValueChange={next => onSelect(next === '__empty__' ? '' : next)} className="gap-0.5">
        {children}
        <Label className="flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1 font-normal hover:bg-accent">
          <RadioGroupItem value="__empty__" />
          <span className="text-muted-foreground">清空跑道</span>
        </Label>
        {showCurrentOutsideGraph && currentValue && (
          <Label className="flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1 font-mono font-normal hover:bg-accent">
            <RadioGroupItem value={currentValue} />
            <span>{currentValue}</span>
          </Label>
        )}
        {runwayOptions.map(runway => (
          <Label
            key={runway}
            className="flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1 font-mono font-normal hover:bg-accent"
          >
            <RadioGroupItem value={runway} />
            <span>{runway}</span>
          </Label>
        ))}
        {!runwayOptions.length && !showCurrentOutsideGraph && (
          <div className="px-2 py-2 text-xs text-muted-foreground">当前机场图暂无可用跑道</div>
        )}
      </RadioGroup>
    </ScrollArea>
  );
}

function submitOnEnter(event: KeyboardEvent, canSave: boolean, onSave: () => void) {
  if (
    event.key !== 'Enter'
    || event.repeat
    || event.nativeEvent.isComposing
    || event.keyCode === 229
    || !canSave
  ) return;
  const target = event.target as HTMLElement | null;
  if (target?.closest('button:not([role="radio"])')) return;
  event.preventDefault();
  onSave();
}

interface RunwayEditorCellProps {
  item: FlightItem;
  runwayOptions: string[];
  onSave(flightKey: string, runway: string | null): Promise<void>;
}

export function RunwayEditorCell({ item, runwayOptions, onSave }: RunwayEditorCellProps) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState(item.runway ?? '');
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    if (saving) return;
    setSaving(true);
    try {
      await onSave(item.flight_key, value.trim() || null);
      setOpen(false);
    } catch {
      // The caller reports failure; retain draft and focus for retry.
    } finally {
      setSaving(false);
    }
  };

  return (
    <Popover
      open={open}
      onOpenChange={nextOpen => {
        setOpen(nextOpen);
        if (nextOpen) setValue(item.runway ?? '');
      }}
    >
      <PopoverTrigger asChild>
        <InlineEditTrigger
          className={
            item.runway
              ? 'runway-edit-trigger'
              : 'runway-edit-trigger text-muted-foreground hover:text-foreground'
          }
          title="修改跑道"
        >
          {item.runway || '选择跑道'}
        </InlineEditTrigger>
      </PopoverTrigger>
      {open && (
        <PopoverContent
          role="dialog"
          aria-label={`编辑 ${item.flight_id} 跑道`}
          className="w-52 space-y-3"
          onKeyDown={event => submitOnEnter(event, !saving, () => void handleSave())}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">修改跑道</span>
            {item.runway && <span className="font-mono text-[11px] text-muted-foreground">{item.runway}</span>}
          </div>
          <RunwayOptionList
            value={value || '__empty__'}
            runwayOptions={runwayOptions}
            currentValue={item.runway}
            onSelect={setValue}
          />
          <PopoverFooter>
            <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button variant="default" size="sm" disabled={saving} onClick={() => void handleSave()}>
              保存
            </Button>
          </PopoverFooter>
        </PopoverContent>
      )}
    </Popover>
  );
}

interface BatchRunwayPopoverProps {
  selectedCount: number;
  disabled: boolean;
  runwayOptions: string[];
  onBatchSaveRunway(runway: string | null): Promise<void>;
}

export function BatchRunwayPopover({
  selectedCount,
  disabled,
  runwayOptions,
  onBatchSaveRunway,
}: BatchRunwayPopoverProps) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    if (saving || value === null) return;
    setSaving(true);
    try {
      await onBatchSaveRunway(value.trim() || null);
      setOpen(false);
    } catch {
      // The caller reports failure; retain draft for retry.
    } finally {
      setSaving(false);
    }
  };

  return (
    <Popover
      open={open}
      onOpenChange={nextOpen => {
        setOpen(nextOpen);
        if (nextOpen) setValue(null);
      }}
    >
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled || !selectedCount}>
          <RoadHorizon className="h-3.5 w-3.5" />
          <span>批量修改跑道</span>
        </Button>
      </PopoverTrigger>
      {open && (
        <PopoverContent
          role="dialog"
          aria-label="批量修改跑道"
          className="w-56 space-y-3"
          onKeyDown={event => submitOnEnter(event, !saving && value !== null, () => void handleSave())}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">批量修改跑道</span>
            <span className="text-[11px] text-muted-foreground tabular-nums">{selectedCount} 条</span>
          </div>
          <RunwayOptionList
            value={value === null ? '__keep__' : value || '__empty__'}
            runwayOptions={runwayOptions}
            onSelect={next => setValue(next === '__keep__' ? null : next)}
          >
            <Label className="flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1 font-normal hover:bg-accent">
              <RadioGroupItem value="__keep__" />
              保持不变
            </Label>
          </RunwayOptionList>
          {value !== null && (
            <p className="m-0 text-[11px] text-muted-foreground tabular-nums">
              将更新 {selectedCount} 条航班为 {value || '空跑道'}
            </p>
          )}
          <PopoverFooter>
            <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button
              variant="default"
              size="sm"
              disabled={saving || value === null}
              onClick={() => void handleSave()}
            >
              保存
            </Button>
          </PopoverFooter>
        </PopoverContent>
      )}
    </Popover>
  );
}

interface RailFlightRunwayPopoverProps {
  defaultOpen?: boolean;
  onOpenChange?(open: boolean): void;
  onRestoreFocus?(): void;
  flightKey: string;
  label: string;
  currentRunway?: string | null;
  runwayOptions: string[];
}

export function RailFlightRunwayPopover({
  defaultOpen = false, onOpenChange, onRestoreFocus,
  flightKey,
  label,
  currentRunway,
  runwayOptions,
}: RailFlightRunwayPopoverProps) {
  const [open, setLocalOpen] = useState(defaultOpen);
  const setOpen = (next: boolean) => {
    setLocalOpen(next);
    onOpenChange?.(next);
  };
  /** undefined = follow resolved currentRunway; '' = clear; non-empty = runway ref */
  const [draft, setDraft] = useState<string | undefined>(undefined);
  const odQuery = useQuery({
    ...flightODOptions(flightKey),
    enabled: open && currentRunway === undefined,
  });
  const resolvedRunway = currentRunway !== undefined
    ? currentRunway
    : odQuery.isFetching || odQuery.isError ? undefined : odQuery.data?.runway;
  const effectiveValue = resolvedRunway === undefined ? null : draft ?? resolvedRunway ?? '';
  const loadingCurrent = open && currentRunway === undefined && odQuery.isFetching;

  const process = useFlightFieldUpdateProcess(runwayFieldUpdate, {
    successMessage: (_result, request) => `已将 ${label} 跑道修改为 ${request.value ?? '空跑道'}`,
  });
  const saving = process.isPending;

  const handleSave = async () => {
    if (resolvedRunway === undefined || effectiveValue === null || saving) return;
    try {
      await process.saveOne(flightKey, effectiveValue);
      setOpen(false);
      setDraft(undefined);
    } catch {
      // The process reports failure; retain draft for retry.
    }
  };

  return (
    <Popover
      open={open}
      onOpenChange={nextOpen => {
        setOpen(nextOpen);
        if (nextOpen) setDraft(undefined);
      }}
    >
      <PopoverTrigger asChild>
        <IconActionButton
          inline
          size="icon-xs"
          reveal="rail"
          label={`修改 ${label} 跑道`}
          tooltip={shortcutHint('runway')}
        >
          <RoadHorizon />
        </IconActionButton>
      </PopoverTrigger>
      {open && (
        <PopoverContent
          onCloseAutoFocus={onRestoreFocus ? event => { event.preventDefault(); onRestoreFocus(); } : undefined}
          side="right"
          align="start"
          role="dialog"
          aria-label={`编辑 ${label} 跑道`}
          className="w-52 space-y-3"
          onKeyDown={event => submitOnEnter(event, !saving && effectiveValue !== null, () => void handleSave())}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">修改跑道</span>
            <span className="font-mono text-[11px] text-muted-foreground">
              {loadingCurrent
                ? '读取中…'
                : resolvedRunway === undefined
                  ? '读取失败'
                  : resolvedRunway || '无跑道'}
            </span>
          </div>
          <RunwayOptionList
            value={effectiveValue === null ? '__unset__' : effectiveValue || '__empty__'}
            runwayOptions={runwayOptions}
            currentValue={resolvedRunway}
            onSelect={setDraft}
          />
          <PopoverFooter>
            <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button
              variant="default"
              size="sm"
              disabled={effectiveValue === null || saving}
              onClick={() => void handleSave()}
            >
              保存
            </Button>
          </PopoverFooter>
        </PopoverContent>
      )}
    </Popover>
  );
}
