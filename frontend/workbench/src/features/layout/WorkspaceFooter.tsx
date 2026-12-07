import { IconActionButton } from '@/components/ui/workbench-shell';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import type { MainView } from '@/state/workbench/types';
import { X } from '@phosphor-icons/react';
import type { DragEvent } from 'react';
import { useEffect } from 'react';
import { useShallow } from 'zustand/react/shallow';

export function LoadingFallback() {
  const error = useStatusStore(store => store.error);
  return (
    <main className="grid h-full w-full place-items-center bg-[var(--canvas)] text-[13px] text-muted-foreground">
      {error || '正在载入工作台…'}
    </main>
  );
}

export function FlightStatusBanner({ flightMode }: { flightMode: boolean }) {
  const { error, status, setStatus } = useStatusStore(
    useShallow(store => ({ error: store.error, status: store.status, setStatus: store.setStatus })),
  );

  useEffect(() => {
    if (!flightMode || error || !status || status === '航班工作台') return;
    const timer = window.setTimeout(() => setStatus('航班工作台'), 3500);
    return () => window.clearTimeout(timer);
  }, [error, flightMode, setStatus, status]);

  if (!flightMode || (!error && (!status || status === '航班工作台'))) return null;

  return (
    <Alert
      variant={error ? 'destructive' : 'default'}
      className="flight-status-toast absolute left-1/2 top-3 z-[1350] w-auto max-w-[min(420px,calc(100%-28px))] -translate-x-1/2 bg-background/95 py-1.5 shadow-md backdrop-blur-xs"
      role={error ? 'alert' : 'status'}
    >
      <span>{error || status}</span>
      <IconActionButton
        variant="ghost"
        size="icon-xs"
        className="h-5 w-5 text-current opacity-70 hover:opacity-100"
        label="关闭提示"
        onClick={() => setStatus('航班工作台')}
      >
        <X className="h-3.5 w-3.5" />
      </IconActionButton>
    </Alert>
  );
}

function GraphStatusBar() {
  const { error, status, clearError } = useStatusStore(
    useShallow(store => ({ error: store.error, status: store.status, clearError: store.clearError })),
  );
  return (
    <div
      className={cn(
        'status relative z-[1150] col-span-full row-start-3 flex h-[34px] items-center justify-center gap-2 border-t border-border px-3.5 text-[11px]',
        error ? 'bg-status-danger-soft text-status-danger' : 'pointer-events-none bg-background text-muted-foreground',
      )}
    >
      <span>{error || status}</span>
      {error && (
        <IconActionButton
          variant="ghost"
          size="icon-xs"
          className="h-5 w-5 text-destructive hover:bg-destructive/10"
          label="清除错误"
          onClick={clearError}
        >
          <X className="h-3 w-3" />
        </IconActionButton>
      )}
    </div>
  );
}

interface WorkspaceFooterProps {
  flightMode: boolean;
  shellLeft: boolean;
  splitView: boolean;
  draggedView: MainView | null;
  splitViews: [MainView, MainView] | null;
  currentView: MainView;
  hasDetail: boolean;
  tabTitle: string;
  onDragOver(event: DragEvent<HTMLElement>): void;
  onDrop(event: DragEvent<HTMLElement>): void;
  onDragStart(event: DragEvent, view: MainView): void;
  onDragEnd(): void;
  onSelectView(view: MainView): void;
}

export function WorkspaceFooter({
  flightMode,
  shellLeft,
  splitView,
  draggedView,
  splitViews,
  currentView,
  hasDetail,
  tabTitle,
  onDragOver,
  onDrop,
  onDragStart,
  onDragEnd,
  onSelectView,
}: WorkspaceFooterProps) {
  if (!flightMode) {
    return <GraphStatusBar />;
  }

  const tabs = [
    { key: 'map' as const, label: '地图', visible: true },
    { key: 'flights' as const, label: '航班', visible: true },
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
        <Button
          key={tab.key}
          variant="ghost"
          size={null}
          type="button"
          draggable
          title={tabTitle}
          className={cn(
            'h-full min-w-[88px] rounded-none cursor-grab border-x border-border/70 px-5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30 active:cursor-grabbing',
            (splitViews ? splitViews.includes(tab.key) : currentView === tab.key)
              ? 'bg-background text-foreground shadow-[inset_0_-2px_0_0_var(--primary)]'
              : 'bg-transparent text-muted-foreground hover:bg-background/60 hover:text-foreground',
          )}
          onDragStart={event => onDragStart(event, tab.key)}
          onDragEnd={onDragEnd}
          onClick={() => onSelectView(tab.key)}
        >
          {tab.label}
        </Button>
      ))}
    </nav>
  );
}
