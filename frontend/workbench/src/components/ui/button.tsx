import * as React from 'react';
import { cva } from 'class-variance-authority';
import type { VariantProps } from 'class-variance-authority';
import { cn } from '@/lib/utils';

const buttonVariants = cva(
  'inline-flex items-center justify-center workbench-control whitespace-nowrap text-[13px] font-medium transition-colors workbench-state-control disabled:pointer-events-none cursor-pointer [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        default: 'bg-primary text-primary-foreground hover:bg-primary/90',
        'destructive-outline': 'border border-status-danger-border bg-status-danger-soft text-status-danger hover:bg-status-danger/10 hover:text-status-danger',
        destructive: 'bg-destructive text-destructive-foreground hover:bg-destructive/90',
        outline: 'border border-border bg-background text-foreground hover:bg-accent hover:text-accent-foreground',
        secondary: 'bg-secondary text-secondary-foreground hover:bg-surface-hover',
        ghost: 'text-foreground hover:bg-accent hover:text-accent-foreground',
        link: 'text-primary underline-offset-4 hover:underline',
      },
      size: {
        default: 'workbench-size-default py-1',
        sm: 'workbench-size-compact text-xs',
        xs: 'workbench-size-inline text-xs',
        icon: 'workbench-size-icon',
        'icon-sm': 'workbench-size-icon-compact',
        'icon-xs': 'workbench-size-icon-inline',
      },
    },
    defaultVariants: {
      variant: 'outline',
      size: 'default',
    },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> { active?: boolean; }

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, active, type = 'button', ...props }, ref) => (
    <button
      ref={ref}
      type={type}
      className={cn(buttonVariants({ variant, size, className }))}
      data-active={active}
      {...props}
    />
  ),
);
Button.displayName = 'Button';

export { buttonVariants };
