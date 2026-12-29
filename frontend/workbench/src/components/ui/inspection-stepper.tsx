import { CaretLeft as ChevronLeft, CaretRight as ChevronRight, Stack as Layers, ArrowsOutSimple as Maximize2, PushPinSlash } from '@phosphor-icons/react';
import { ControlGroup, SegmentedFilter, SegmentedFilterItem } from './control-layout';
import { Button } from './button';
import { IconActionButton } from './workbench-shell';

interface InspectionStepperProps {
  total: number;
  currentIndex: number;
  onPrev(): void;
  onNext(): void;
  onShowAll(): void;
  hints: { previous: string; next: string; exit: string };
}

/** Compact sequential inspection bar for stepping through map flights or routes one by one. */
export function InspectionStepper({
  total,
  currentIndex,
  onPrev,
  onNext,
  onShowAll,
  hints,
}: InspectionStepperProps) {
  if (total === 0) return null;
  const isolated = currentIndex >= 0;

  return (
    <div className="flex shrink-0 items-center justify-between gap-1.5 border-b border-border bg-background px-2.5 py-1.5">
      <ControlGroup spacing="inline" className="flex-nowrap">
        <IconActionButton
          variant="outline"
          size="icon-xs"
          inline
          label="上一条"
          tooltip={hints.previous}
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
          inline
          label="下一条"
          tooltip={hints.next}
          disabled={isolated && currentIndex === total - 1}
          onClick={onNext}
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </IconActionButton>
      </ControlGroup>
      <Button
        variant={isolated ? 'secondary' : 'ghost'}
        size="xs"
        disabled={!isolated}
        title={hints.exit}
        onClick={onShowAll}
      >
        <Layers className="h-3 w-3" />
        <span>全部</span>
      </Button>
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
        inline
        label={fitLabel}
        tooltipSide="top"
        disabled={disabled}
        onClick={onFitAll}
      >
        <Maximize2 />
      </IconActionButton>
      <IconActionButton
        size="icon-xs"
        inline
        label={clearLabel}
        tooltipSide="top"
        disabled={disabled}
        onClick={onClear}
      >
        <PushPinSlash />
      </IconActionButton>
    </div>
  );
}


export function InspectionSourceSwitch({ source, label, onTable, onManual }: {
  source: string; label: string; onTable(): void; onManual(): void;
}) {
  return <SegmentedFilter role="group" aria-label={label}>
    <SegmentedFilterItem pressed={source === 'table'} aria-pressed={source === 'table'} onClick={onTable}>跟随表格</SegmentedFilterItem>
    <SegmentedFilterItem pressed={source === 'manual'} aria-pressed={source === 'manual'} onClick={onManual}>自选列表</SegmentedFilterItem>
  </SegmentedFilter>;
}

interface MapRailPaginationFooterProps {
  source: 'table' | 'manual';
  loading?: boolean;
  page: number;
  totalPages: number;
  onChangePage(delta: -1 | 1): void;
  manualEmpty: boolean;
  fitLabel: string;
  clearLabel: string;
  onFitAll(): void;
  onClear(): void;
}

/** Shared bottom footer switching between table-page navigation and manual-map actions. */
export function MapRailPaginationFooter({
  source,
  loading = false,
  page,
  totalPages,
  onChangePage,
  manualEmpty,
  fitLabel,
  clearLabel,
  onFitAll,
  onClear,
}: MapRailPaginationFooterProps) {
  if (source === 'table') {
    return (
      <div className="flex justify-between border-t border-border p-2">
        <Button size="sm" variant="outline" disabled={loading || page <= 1} onClick={() => onChangePage(-1)}>上一页</Button>
        <Button size="sm" variant="outline" disabled={loading || page >= totalPages} onClick={() => onChangePage(1)}>下一页</Button>
      </div>
    );
  }
  return (
    <MapRailFooter
      disabled={manualEmpty}
      fitLabel={fitLabel}
      clearLabel={clearLabel}
      onFitAll={onFitAll}
      onClear={onClear}
    />
  );
}
