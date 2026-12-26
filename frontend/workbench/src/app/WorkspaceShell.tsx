import type { ReactNode, HTMLAttributes } from 'react';
import { cn } from '@/lib/utils';
import { Header } from '@/features/layout/Header';
import { RailResizer, RestoreRailWidth } from '@/features/layout/RailResizer';
import { HotkeysProvider } from '@tanstack/react-hotkeys';
import { useRailLayout, type useWorkspaceLayout } from './useWorkspaceLayout';

interface WorkspaceShellProps {
  layout: ReturnType<typeof useWorkspaceLayout>;
  trafficRail?: boolean;
  splitterResizing?: boolean;
  dropSide?: 'left' | 'right' | null;
  mainInteractions?: Pick<HTMLAttributes<HTMLElement>, 'onDragOver' | 'onDragLeave' | 'onDrop'>;
  headerActions?: ReactNode;
  hasUnsavedChanges?: boolean;
  left: ReactNode;
  right: { id: string; content: ReactNode; exclusive?: boolean } | null;
  footer: ReactNode;
  children: ReactNode;
  overlay?: ReactNode;
}
export function WorkspaceShell({ layout, headerActions, hasUnsavedChanges,
  left, right, footer, children, overlay, trafficRail, splitterResizing = false, dropSide, mainInteractions }: WorkspaceShellProps) {
  const { headerHidden, leftOpen: shellLeft } = layout;
  const { showRightRail, gridTemplateColumns, toggleRight } = useRailLayout(layout, right?.id ?? null);
  return <div className={cn('grid h-full w-full grid-rows-[var(--workspace-header-height)_minmax(0,1fr)_34px] overflow-hidden bg-[var(--canvas)]',
    trafficRail && '[--left-sidebar-width:var(--traffic-sidebar-width)]',
    headerHidden ? '[--workspace-header-height:0px]' : '[--workspace-header-height:56px]')}
    style={{ gridTemplateColumns }}>
    <RestoreRailWidth />
    <Header hidden={headerHidden} leftOpen={layout.leftOpen} rightOpen={showRightRail} showRightToggle={right !== null}
      hasUnsavedChanges={hasUnsavedChanges} actions={headerActions}
      onLeft={() => layout.setLeftOpen(value => !value)} onRight={toggleRight} />
    {left}
    <main className={cn('workspace relative z-[1] row-start-2 min-h-0 min-w-0',
      shellLeft ? 'col-start-2' : 'col-start-1', splitterResizing && 'splitter-resizing')}
      {...mainInteractions}>
      {children}
      {dropSide && <div className={cn(
        'pointer-events-none absolute bottom-3 top-3 z-[1400] grid w-[calc(50%-18px)] place-items-center rounded-lg border-2 border-dashed border-muted-foreground bg-primary/10 text-sm font-semibold text-foreground backdrop-blur-[1px]',
        dropSide === 'left' ? 'left-3' : 'right-3')}>
        在{dropSide === 'left' ? '左' : '右'}侧打开
      </div>}
    </main>
    {right && <div hidden={!showRightRail} className={cn('right-rail row-start-2 min-h-0 min-w-0 overflow-hidden border-l border-border bg-background',
      shellLeft ? 'col-start-3' : 'col-start-2',
      'max-md:fixed max-md:bottom-[34px] max-md:right-0 max-md:top-[var(--workspace-header-height)] max-md:z-[1250] max-md:w-[min(320px,85vw)] max-md:shadow-xl')}>
      <HotkeysProvider enabled={showRightRail} scope={right.exclusive ? 'confirmation' : undefined} exclusive={right.exclusive}>{right.content}</HotkeysProvider>
    </div>}
    {shellLeft && <RailResizer side={trafficRail ? "traffic" : "left"} />}
    {showRightRail && <RailResizer side="right" />}
    {footer}{overlay}
  </div>;
}
