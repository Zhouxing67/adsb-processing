import { CircleNotch as Loader2 } from '@phosphor-icons/react';
import { cn } from '@/lib/utils';

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn('h-5 w-5 animate-spin text-primary', className)} aria-hidden="true" />;
}
