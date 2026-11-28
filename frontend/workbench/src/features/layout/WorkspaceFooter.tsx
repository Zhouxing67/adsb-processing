import { X } from 'lucide-react';
import type { DragEvent } from 'react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import type { MainView } from '@/app/WorkbenchContext';

interface WorkspaceFooterProps {
  flightMode: boolean;
  shellLeft: boolean;
  splitView: boolean;
  draggedView: MainView | null;
  dualMap: boolean;
  splitViews: [MainView, MainView] | null;
  currentView: MainView;
  hasDetail: boolean;
  error: string;
  status: string;
  tabTitle: string;
  onDragOver(event: DragEvent<HTMLElement>): void;
  onDrop(event: DragEvent<HTMLElement>): void;
  onDragStart(event: DragEvent, view: MainView): void;
  onDragEnd(): void;
  onSelectView(view: MainView): void;
  onClearError(): void;
}

export function WorkspaceFooter({
  flightMode,
  shellLeft,
  splitView,
  draggedView,
  dualMap,
  splitViews,
  currentView,
  hasDetail,
  error,
  status,
  tabTitle,
  onDragOver,
  onDrop,
  onDragStart,
  onDragEnd,
  onSelectView,
  onClearError,
}: WorkspaceFooterProps) {
  if (!flightMode) {
    return (
      <div
        className={cn(
          'status relative z-[1150] col-span-full row-start-3 flex h-[34px] items-center justify-center gap-2 border-t border-border px-3.5 text-[11px]',
          error ? 'bg-red-50 text-destructive' : 'pointer-events-none bg-background text-muted-foreground',
        )}
      >
        <span>{error || status}</span>
        {error && (
          <Button
            variant="ghost"
            size="icon-xs"
            className="h-5 w-5 text-destructive hover:bg-destructive/10"
            aria-label="清除错误"
            onClick={onClearError}
          >
            <X className="h-3 w-3" />
          </Button>
        )}
      </div>
    );
  }

  const tabs = [
    { key: 'map' as const, label: dualMap ? '航班地图' : '地图', visible: true },
    { key: 'flights' as const, label: '航班', visible: true },
    { key: 'route-map' as const, label: '路径地图', visible: dualMap },
    { key: 'routes' as const, label: '路径库', visible: true },
    { key: 'observations' as const, label: '观测记录', visible: hasDetail },
  ];

  return (
    <nav
      className={cn(
        'main-tabs relative z-[1300] row-start-3 flex h-[34px] items-stretch justify-center border-t border-border bg-muted transition-colors',
        shellLeft ? 'col-start-2' : 'col-start-1',
        splitView && draggedView && 'tabs-drop-target bg-accent ring-2 ring-inset ring-muted-foreground',
      )}
      aria-label="航班主视图"
      onDragOver={onDragOver}
      onDrop={onDrop}
    >
      {tabs.filter(tab => tab.visible).map(tab => (
        <button
          key={tab.key}
          type="button"
          draggable
          title={tabTitle}
          className={cn(
            'min-w-[88px] cursor-grab border-x border-border/70 px-5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30 active:cursor-grabbing',
            (splitViews ? splitViews.includes(tab.key) : currentView === tab.key)
              ? 'bg-background text-foreground shadow-[inset_0_-2px_0_0_var(--primary)]'
              : 'bg-transparent text-muted-foreground hover:bg-background/60 hover:text-foreground',
          )}
          onDragStart={event => onDragStart(event, tab.key)}
          onDragEnd={onDragEnd}
          onClick={() => onSelectView(tab.key)}
        >
          {tab.label}
        </button>
      ))}
    </nav>
  );
}
