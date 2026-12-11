import { CaretLeft as ChevronLeft, CaretRight as ChevronRight, Stack as Layers, ArrowsOutSimple as Maximize2, Trash as Trash2 } from '@phosphor-icons/react';
import { Button } from './button';
import { IconActionButton } from './workbench-shell';

interface InspectionStepperProps {
  total: number;
  currentIndex: number;
  onPrev(): void;
  onNext(): void;
  onShowAll?(): void;
  showAllShortcut?: string | null;
  showAllHint?: string;
}

/** Compact sequential inspection bar for stepping through map flights or routes one by one. */
export function InspectionStepper({
  total,
  currentIndex,
  onPrev,
  onNext,
  onShowAll,
  showAllShortcut = 'Esc', showAllHint,
}: InspectionStepperProps) {
  if (total === 0) return null;
  const isolated = currentIndex >= 0;

  return (
    <div className="flex shrink-0 items-center justify-between gap-1.5 border-b border-border bg-background px-2.5 py-1.5">
      <div className="flex items-center gap-0.5">
        <IconActionButton
          variant="outline"
          size="icon-xs"
          className="h-6 w-6"
          label="上一条"
          tooltip="上一条（↑ / ←）"
          disabled={isolated && currentIndex === 0}
          onClick={onPrev}
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </IconActionButton>
        <span className="min-w-[64px] px-1.5 text-center text-xs font-medium text-foreground tabular-nums">
          {isolated ? `${currentIndex + 1} / ${total}` : `全部 ${total}`}
        </span>
        <IconActionButton
          variant="outline"
          size="icon-xs"
          className="h-6 w-6"
          label="下一条"
          tooltip="下一条（↓ / →）"
          disabled={isolated && currentIndex === total - 1}
          onClick={onNext}
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </IconActionButton>
      </div>
      {onShowAll && <Button
        variant={isolated ? 'secondary' : 'ghost'}
        size="xs"
        disabled={!isolated}
        className="h-6 gap-1 px-2 text-[11px]"
        title={showAllHint ?? (showAllShortcut ? `全部 (${showAllShortcut})` : '全部')}
        onClick={onShowAll}
      >
        <Layers className="h-3 w-3" />
        <span>全部</span>
      </Button>}
    </div>
  );
}

interface MapRailFooterProps {
  disabled: boolean;
  fitLabel: string;
  clearLabel: string;
  onFitAll(): void;
  onClear(): void;
}

/** Shared bottom action bar for map selection rails (fit all + clear). */
export function MapRailFooter({ disabled, fitLabel, clearLabel, onFitAll, onClear }: MapRailFooterProps) {
  return (
    <div className="flex shrink-0 items-center justify-end gap-1 border-t border-border bg-muted/70 px-3 py-1.5">
      <IconActionButton
        size="icon-xs"
        className="text-muted-foreground hover:text-foreground [&_svg]:size-3.5"
        label={fitLabel}
        tooltipSide="top"
        disabled={disabled}
        onClick={onFitAll}
      >
        <Maximize2 />
      </IconActionButton>
      <IconActionButton
        size="icon-xs"
        className="text-muted-foreground hover:text-destructive [&_svg]:size-3.5"
        label={clearLabel}
        tooltipSide="top"
        disabled={disabled}
        onClick={onClear}
      >
        <Trash2 />
      </IconActionButton>
    </div>
  );
}


export function InspectionSourceSwitch({ source, label, onTable, onManual }: {
  source: string; label: string; onTable(): void; onManual(): void;
}) {
  return <div role="group" aria-label={label} className="flex shrink-0 items-center gap-1">
    <Button size="xs" variant={source === 'table' ? 'secondary' : 'ghost'} aria-pressed={source === 'table'} onClick={onTable}>表格投影</Button>
    <Button size="xs" variant={source === 'manual' ? 'secondary' : 'ghost'} aria-pressed={source === 'manual'} onClick={onManual}>手动维护</Button>
  </div>;
}
