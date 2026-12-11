import { forwardRef } from 'react';
import { Badge, type BadgeProps } from './badge';
import { cn } from '@/lib/utils';

export type StatusTone = 'neutral' | 'success' | 'warning' | 'danger';
export interface StatusPresentation { label: string; tone: StatusTone }
interface StatusBadgeProps extends Omit<BadgeProps, 'variant'> {
  tone?: StatusTone;
  compact?: boolean;
}
const variants = { neutral: 'outline', success: 'success', warning: 'warning', danger: 'destructive' } as const;

/** Primary statuses use a dot; supplementary facts explicitly opt out. */
export const StatusBadge = forwardRef<HTMLSpanElement, StatusBadgeProps>(({ tone = 'neutral', compact = false, dot = true, className, ...props }, ref) => {
  return <Badge ref={ref} {...props} dot={dot} variant={variants[tone]} data-compact={compact}
    className={cn('workbench-status', className)} />;
});
StatusBadge.displayName = 'StatusBadge';
