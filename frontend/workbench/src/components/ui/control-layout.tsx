import type { ComponentProps, HTMLAttributes } from 'react';
import { Toggle } from './toggle';
import { Card } from './card';
import { Separator } from './separator';
import { cn } from '@/lib/utils';

export function FilterRow({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('workbench-filter-row', className)} {...props} />;
}
export function ControlGroup({ className, spacing = 'controls', wrap = true, ...props }: HTMLAttributes<HTMLDivElement> & { spacing?: 'controls' | 'groups' | 'inline'; wrap?: boolean }) {
  return <div data-spacing={spacing} data-wrap={wrap} className={cn('workbench-control-group', className)} {...props} />;
}
export function BulkActionBar({ className, active, ...props }: HTMLAttributes<HTMLDivElement> & { active: boolean }) {
  return <div data-active={active} className={cn('workbench-bulk-bar transition-colors', className)} {...props} />;
}
export function SegmentedFilter({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('workbench-segmented-filter', className)} {...props} />;
}
export function FloatingToolbar({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <Card surface="floating" className={cn('workbench-floating-toolbar', className)} {...props} />;
}
export function ToolbarSeparator({ className, ...props }: Omit<ComponentProps<typeof Separator>, 'orientation'>) {
  return <Separator orientation="vertical" className={cn('workbench-toolbar-separator', className)} {...props} />;
}

/** Supporting panel sections share insets with the main filters. */
export function PanelSection({ className, tone = 'muted', ...props }: HTMLAttributes<HTMLDivElement> & { tone?: 'muted' | 'plain' }) {
  return <div data-tone={tone} className={cn('workbench-panel-section', className)} {...props} />;
}
export function MetricGrid({ className, columns = 3, ...props }: HTMLAttributes<HTMLDivElement> & { columns?: 2 | 3 | 4 }) {
  return <div data-columns={columns} className={cn('workbench-metric-grid', className)} {...props} />;
}

/** Shared compact segmented choice; callbacks remain with the consumer. */
export function SegmentedFilterItem({ className, ...props }: ComponentProps<typeof Toggle>) {
  return <Toggle size="sm" className={cn('workbench-segmented-item', className)} {...props} />;
}
