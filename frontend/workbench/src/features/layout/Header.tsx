import { ShortcutHelp } from './ShortcutHelp';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { SidebarSimple as PanelLeft, SidebarSimple as PanelRight } from '@phosphor-icons/react';
import type { ReactNode } from 'react';

import { Badge } from '@/components/ui/badge';
import { IconActionButton } from '@/components/ui/workbench-shell';

interface HeaderProps {
  hidden: boolean;
  hasUnsavedChanges?: boolean;
  actions?: ReactNode;
  leftOpen: boolean;
  rightOpen: boolean;
  showRightToggle?: boolean;
  onLeft(): void;
  onRight(): void;
}

export function Header({ hidden, hasUnsavedChanges = false, actions, leftOpen, rightOpen, showRightToggle = true, onLeft, onRight }: HeaderProps) {
  const state = useWorkbenchState();
  return (
    <header hidden={hidden} className="relative z-[1200] col-span-full row-start-1 flex h-full items-center gap-2.5 border-b border-border bg-background px-4">
      <IconActionButton
        className="text-muted-foreground hover:text-foreground"
        label="切换左侧栏"
        tooltip={leftOpen ? '收起左侧栏' : '展开左侧栏'}
        aria-expanded={leftOpen}
        onClick={onLeft}
      >
        <PanelLeft className="h-4 w-4" />
      </IconActionButton>

      <div
        aria-hidden="true"
        className="grid h-7 w-7 shrink-0 place-items-center rounded-md border border-primary/20 bg-primary/10 text-primary"
      >
        <svg viewBox="0 0 20 20" fill="none" className="h-4 w-4">
          <path d="M5 3v14" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          <path d="M5 13c4 0 5-2 7-5.5L15 3" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          <path d="M9.5 11.5L15 16" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          <circle cx="15" cy="3" r="1.5" fill="currentColor" />
          <circle cx="15" cy="16" r="1.5" fill="currentColor" />
        </svg>
      </div>

      <div className="flex min-w-0 items-center gap-2.5">
        <strong className="truncate text-sm font-semibold tracking-tight text-foreground">
          Airport Workbench
        </strong>
        <span aria-hidden="true" className="h-3.5 w-px shrink-0 bg-border" />
        <span className="truncate font-mono text-[11px] text-muted-foreground tabular-nums">
          {!state
            ? '载入中…'
            : state.flight_mode
              ? '航班工作台'
              : `${state.node_count} 个节点，${state.edge_count} 条边`}
        </span>
        {hasUnsavedChanges && (
          <Badge dot variant="warning" title="有未保存的图修改">
            未保存
          </Badge>
        )}
      </div>

      <div className="ml-auto flex items-center gap-1.5">
        <ShortcutHelp />
        {actions}
      </div>

      {showRightToggle && (
        <IconActionButton
          className="text-muted-foreground hover:text-foreground"
          label="切换右侧栏"
          tooltip={rightOpen ? '收起右侧栏' : '展开右侧栏'}
          aria-expanded={rightOpen}
          onClick={onRight}
        >
          <PanelRight mirrored className="h-4 w-4" />
        </IconActionButton>
      )}


    </header>
  );
}
