import * as React from 'react';
import { cn } from '@/lib/utils';

export function Empty({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center gap-1.5 px-4 py-8 text-center text-xs text-muted-foreground',
        className,
      )}
      {...props}
    />
  );
}

export function EmptyDescription({ className, ...props }: React.HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn('m-0 text-xs text-muted-foreground', className)} {...props} />;
}
