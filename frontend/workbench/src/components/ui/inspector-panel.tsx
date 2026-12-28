import type { ReactNode } from 'react';
import { ArrowLeft, X } from '@phosphor-icons/react';
import { IconActionButton, ViewHeader } from './workbench-shell';
import { ScrollArea } from './scroll-area';

interface InspectorPanelProps {
  title: string;
  subtitle?: string;
  badge?: ReactNode;
  marker?: ReactNode;
  closeLabel: string;
  onClose(): void;
  backLabel?: string;
  onBack?(): void;
  scrollBody?: boolean;
  children: ReactNode;
  footer?: ReactNode;
}

export function InspectorPanel({
  title, subtitle, badge, marker, closeLabel, onClose, backLabel, onBack, scrollBody = true, children, footer,
}: InspectorPanelProps) {
  return (
    <aside aria-label={title} className="details relative flex h-full min-h-0 w-full min-w-0 flex-col bg-background">
      <ViewHeader>
        <div className="flex min-w-0 items-center gap-2">
          {onBack && (
            <IconActionButton label={backLabel ? '返回 ' + backLabel : '返回机位组列表'} onClick={onBack}>
              <ArrowLeft />
            </IconActionButton>
          )}
          {marker}
          <div className="min-w-0">
            <h2 className="m-0 truncate text-[15px] font-semibold text-foreground" title={title}>{title}</h2>
            {subtitle && <p className="m-0 truncate font-mono text-xs text-muted-foreground" title={subtitle}>{subtitle}</p>}
          </div>
          {badge}
        </div>
        <IconActionButton label={closeLabel} onClick={onClose}><X /></IconActionButton>
      </ViewHeader>
      {scrollBody ? (
        <ScrollArea className="min-h-0 flex-1 [overflow-wrap:anywhere]">{children}</ScrollArea>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col [overflow-wrap:anywhere]">{children}</div>
      )}
      {footer && (
        <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-border bg-background px-4 py-3">
          {footer}
        </div>
      )}
    </aside>
  );
}
