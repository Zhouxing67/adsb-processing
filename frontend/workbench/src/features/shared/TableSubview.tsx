import { ArrowLeft } from '@phosphor-icons/react';
import { ViewHeader } from '@/components/ui/workbench-shell';
import { shortcutHint } from '@/domain/shortcuts';
import { Button } from '@/components/ui/button';
import { TableCell } from '@/components/ui/table';
import { useLayoutEffect, useRef, type ReactNode } from 'react';

// Keep the parent table mounted. Its workflow owns inspection commands above this boundary.
export function TableSubview({ children, detail, active = true }: {
  children: ReactNode;
  detail: ReactNode;
  active?: boolean;
}) {
  const parent = useRef<HTMLDivElement>(null);
  const open = Boolean(detail);
  const wasOpen = useRef(open);
  useLayoutEffect(() => {
    if (active && wasOpen.current && !open) {
      parent.current?.querySelector<HTMLElement>(':scope > [tabindex]')?.focus({ preventScroll: true });
    }
    wasOpen.current = open;
  }, [active, open]);
  return <>
    <div ref={parent} hidden={!active || open} className="absolute inset-0">
      {children}
    </div>
    {active && detail}
  </>;
}

export function SubviewCountCell({ count, label, onOpen }: {
  count: number;
  label: string;
  onOpen(): void;
}) {
  return <TableCell kind="numeric">{count > 0
    ? <Button variant="ghost" size="xs" className="table-cell-link text-primary hover:text-primary"
        title={label} aria-label={`${label} ${count}`} onClick={onOpen}>{count}</Button>
    : 0}</TableCell>;
}

export function DetailViewHeader({ parent, title, onBack, disabled, actions, children }: {
  parent: string;
  title: string;
  onBack(): void;
  disabled?: boolean;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return <ViewHeader className="h-auto min-h-14 flex-wrap gap-x-3 gap-y-1 py-1">
    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-0.5">
      <div className="flex items-center gap-2 whitespace-nowrap">
        <Button variant="ghost" size="xs" className="-ml-2 text-muted-foreground"
          title={shortcutHint('back', '返回' + parent)} onClick={onBack} disabled={disabled}>
          <ArrowLeft />{parent}
        </Button>
        <span aria-hidden="true" className="text-muted-foreground/50">/</span>
        <h2 className="text-sm font-semibold">{title}</h2>
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        {children}
      </div>
    </div>
    {actions}
  </ViewHeader>;
}
