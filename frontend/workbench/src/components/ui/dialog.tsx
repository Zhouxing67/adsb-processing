import { HotkeysProvider } from '@tanstack/react-hotkeys';
import { useLayoutEffect, useRef, type ReactNode } from 'react';
import { cn } from '@/lib/utils';

interface DialogProps {
  open: boolean;
  label: string;
  onDismiss(): void;
  className?: string;
  children: ReactNode;
}

/** Keep content mounted so a suspended workflow retains its scroll position. */
export function Dialog({ open, label, onDismiss, className, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    if (open) dialog.showModal();
    else dialog.close();
  }, [open]);

  return (
    <dialog ref={ref} aria-label={label} aria-modal="true"
      onKeyDownCapture={event => {
        if (event.key !== 'Escape' || event.nativeEvent.isComposing) return;
        event.preventDefault();
        event.stopPropagation();
        onDismiss();
      }}
      onCancel={event => { event.preventDefault(); onDismiss(); }}
      onClick={event => { if (event.target === event.currentTarget) onDismiss(); }}
      className={cn('fixed inset-0 m-auto overflow-hidden rounded-lg border border-border bg-background p-0 text-foreground shadow-xl backdrop:bg-black/40', className)}>
      <HotkeysProvider scope="dialog" enabled={open} exclusive>{children}</HotkeysProvider>
    </dialog>
  );
}
