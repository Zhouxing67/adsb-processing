import { BulkActionBar, ControlGroup } from '@/components/ui/control-layout';
import { ODBulk } from './ODBackfill';
import { Flag, Prohibit as FlagOff, MapPinPlus, X } from '@phosphor-icons/react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { cn } from '@/lib/utils';
import type { MatchStatus } from '@/api/types';
import { BatchStandPopover } from './BatchStandPopover';
import { BatchRunwayPopover } from './RunwayEditor';
import { RouteImportPopover } from './RouteImportPopover';

function MatchProgressStrip({ progress }: { progress: MatchStatus['progress'] | null }) {
  const hasProgressActivity = Boolean(
    progress && progress.waiting + progress.running + progress.success + progress.failed > 0,
  );
  if (!hasProgressActivity || !progress) return null;

  return (
    <section className="flex shrink-0 items-center gap-4 border-b border-border bg-muted/70 px-4 py-1.5 text-[11px]">
      <strong className="font-medium text-foreground">批量任务</strong>
      <dl className="m-0 flex items-center gap-4 tabular-nums">
        <div className="flex items-baseline gap-1">
          <dt className="text-muted-foreground">等待</dt>
          <dd className="m-0 font-semibold text-foreground">{progress.waiting}</dd>
        </div>
        <div className="flex items-baseline gap-1">
          <dt className="text-muted-foreground">运行</dt>
          <dd className="m-0 font-semibold text-accent-amber">{progress.running}</dd>
        </div>
        <div className="flex items-baseline gap-1">
          <dt className="text-muted-foreground">成功</dt>
          <dd className="m-0 font-semibold text-accent-teal">{progress.success}</dd>
        </div>
        <div className="flex items-baseline gap-1">
          <dt className="text-muted-foreground">失败</dt>
          <dd className="m-0 font-semibold text-destructive">{progress.failed}</dd>
        </div>
      </dl>
    </section>
  );
}

interface FlightBulkBarProps {
  decode(keys: string[]): Promise<void>;
  selectionBlocked?: boolean;
  getSelected(): string[] | null;
  progress: MatchStatus['progress'] | null;
  selectedCount: number;
  allPageSelected: boolean;
  allResultsChecked: boolean;
  resultsDisabled: boolean;
  mutatingIssues: boolean;
  standOptions: string[];
  runwayOptions: string[];
  addingProgress: { done: number; total: number } | null;
  tracking: boolean;
  onTogglePage(): void;
  onToggleAllResults(checked: boolean): void;
  onClearSelection(): void;
  onArchiveIssues(): void;
  onRemoveIssues(): void;
  onBatchSaveStand(standValue: string | null): Promise<void>;
  onBatchSaveRunway(runway: string | null): Promise<void>;
  onAddSelectedToMap(): void;
  onCancelAddToMap(): void;
  onRequestSubmit(): void;
}

export function FlightBulkBar({
  decode,
  selectionBlocked = false,
  getSelected,
  progress,
  selectedCount,
  allPageSelected,
  allResultsChecked,
  resultsDisabled,
  mutatingIssues,
  standOptions,
  runwayOptions,
  addingProgress,
  tracking,
  onTogglePage,
  onToggleAllResults,
  onClearSelection,
  onArchiveIssues,
  onRemoveIssues,
  onBatchSaveStand,
  onBatchSaveRunway,
  onAddSelectedToMap,
  onCancelAddToMap,
  onRequestSubmit,
}: FlightBulkBarProps) {
  return (
    <>
      <BulkActionBar active={selectedCount > 0}>
        <ControlGroup spacing="groups">
          <Label className="inline-flex cursor-pointer items-center gap-1.5 font-normal text-foreground">
            <Checkbox
              aria-label="选择本页航班"
              checked={allPageSelected}
              onCheckedChange={onTogglePage}
            />
            <span>选择本页</span>
          </Label>
          <Label className="inline-flex cursor-pointer items-center gap-1.5 font-normal text-foreground">
            <Checkbox
              aria-label="选择全部结果"
              disabled={resultsDisabled}
              checked={allResultsChecked}
              onCheckedChange={checked => onToggleAllResults(checked === true)}
            />
            <span>选择全部结果</span>
          </Label>
          {selectedCount > 0 && (
            <IconActionButton
              variant="ghost"
              size="icon-xs"
              label="清空所选航班"
              onClick={onClearSelection}
            >
              <X className="h-3.5 w-3.5" />
            </IconActionButton>
          )}
          <span
            className={cn(
              'font-mono text-[11px] tabular-nums',
              selectedCount > 0 ? 'font-medium text-primary' : 'text-muted-foreground/75',
            )}
          >
            已选 {selectedCount} 条
          </span>
        </ControlGroup>

        <ControlGroup>
          <BatchStandPopover
            selectedCount={selectedCount}
            disabled={tracking || selectionBlocked}
            standOptions={standOptions}
            onBatchSaveStand={onBatchSaveStand}
          />
          <BatchRunwayPopover
            selectedCount={selectedCount}
            disabled={tracking || selectionBlocked}
            runwayOptions={runwayOptions}
            onBatchSaveRunway={onBatchSaveRunway}
          />
          <ODBulk decode={decode} selectedCount={selectedCount} disabled={tracking || selectionBlocked} getSelected={getSelected} />
          <IconActionButton
            variant="outline"
            disabled={!selectedCount || mutatingIssues || selectionBlocked}
            label="加入异常"
            tooltip="加入异常归档"
            onClick={onArchiveIssues}
          >
            <Flag className="h-3.5 w-3.5" />
          </IconActionButton>
          <IconActionButton
            disabled={!selectedCount || mutatingIssues || selectionBlocked}
            label="移出异常"
            tooltip="移出异常归档"
            onClick={onRemoveIssues}
          >
            <FlagOff className="h-3.5 w-3.5" />
          </IconActionButton>
          <IconActionButton
            variant="outline"
            size={addingProgress ? 'sm' : 'icon-sm'}
            disabled={!selectedCount || Boolean(addingProgress) || selectionBlocked}
            label="所选加入地图"
            onClick={onAddSelectedToMap}
          >
            <MapPinPlus className="h-3.5 w-3.5" />
            {addingProgress && (
              <span className="tabular-nums">
                {addingProgress.done}/{addingProgress.total}
              </span>
            )}
          </IconActionButton>
          {addingProgress && (
            <Button variant="ghost" size="sm" onClick={onCancelAddToMap}>
              取消
            </Button>
          )}
          <RouteImportPopover disabled={tracking} selectionBlocked={selectionBlocked} getSelected={getSelected} />
          <Button
            variant={selectedCount > 0 ? 'default' : 'outline'}
            size="sm"
            disabled={!selectedCount || tracking || selectionBlocked}
            onClick={onRequestSubmit}
          >
            {tracking ? '匹配中…' : '匹配所选航班'}
          </Button>
        </ControlGroup>
      </BulkActionBar>

      {tracking && <MatchProgressStrip progress={progress} />}
    </>
  );
}
