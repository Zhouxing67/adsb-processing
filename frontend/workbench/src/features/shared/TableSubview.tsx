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
