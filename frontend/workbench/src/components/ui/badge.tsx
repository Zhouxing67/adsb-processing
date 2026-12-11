import * as React from 'react';
import { cva } from 'class-variance-authority';
import type { VariantProps } from 'class-variance-authority';
import { cn } from '@/lib/utils';

const badgeVariants = cva(
  'inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 text-[11px] font-medium transition-colors tabular-nums',
  {
    variants: {
      variant: {
        default: 'bg-primary text-primary-foreground',
        secondary: 'bg-secondary text-secondary-foreground',
        outline: 'border border-border bg-background text-foreground',
        destructive: 'border border-status-danger-border bg-status-danger-soft text-status-danger',
        success: 'border border-status-success-border bg-status-success-soft text-status-success',
        warning: 'border border-status-warning-border bg-status-warning-soft text-status-warning',
      },
    },
    defaultVariants: {
      variant: 'secondary',
    },
  },
);

const DOT_TONES: Record<NonNullable<VariantProps<typeof badgeVariants>['variant']>, string> = {
  default: 'bg-primary-foreground',
  secondary: 'bg-muted-foreground/70',
  outline: 'bg-muted-foreground',
  destructive: 'bg-status-danger',
  success: 'bg-status-success',
  warning: 'bg-status-warning',
};

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {
  dot?: boolean;
}

export const Badge = React.forwardRef<HTMLSpanElement, BadgeProps>(({ className, variant, dot = false, children, ...props }, ref) => {
  const tone = variant ?? 'secondary';
  return (
    <span
      ref={ref}
      className={cn(
        badgeVariants({ variant: dot ? 'outline' : variant }),
        dot && 'bg-background text-foreground',
        className,
      )}
      {...props}
    >
      {dot && <span aria-hidden="true" className={cn('h-1.5 w-1.5 shrink-0 rounded-full', DOT_TONES[tone])} />}
      {children}
    </span>
  );
});
Badge.displayName = 'Badge';
