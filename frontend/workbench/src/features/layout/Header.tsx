import { ShortcutHelp } from './ShortcutHelp';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { useGraphCommands } from '@/features/graph-editor/useGraphCommands';
import { useEditorStore } from '@/state/editor/useEditorStore';
import { SidebarSimple as PanelLeft, SidebarSimple as PanelRight, ArrowUUpLeft as Undo2 } from '@phosphor-icons/react';
import { useState } from 'react';

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { IconActionButton } from '@/components/ui/workbench-shell';

interface HeaderProps {
  editing: boolean;
  leftOpen: boolean;
  rightOpen: boolean;
  showRightToggle?: boolean;
  onLeft(): void;
  onRight(): void;
}

export function Header({ editing, leftOpen, rightOpen, showRightToggle = true, onLeft, onRight }: HeaderProps) {
  const workbenchState = useWorkbenchState();
  const hasUnsavedChanges = useEditorStore(store => store.hasUnsavedChanges);
  const { runGraphCommand } = useGraphCommands();
  const state = workbenchState;
  const [finishOpen, setFinishOpen] = useState(false);

  const command = async (path: '/api/undo' | '/api/save' | '/api/finish') => {
    await runGraphCommand(path);
  };

  return (
    <header className="relative z-[1200] col-span-full row-start-1 flex h-14 items-center gap-2.5 border-b border-border bg-background px-4">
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
        {state?.capabilities.can_edit_graph && editing && (
          <>
            <Button
              variant="ghost"
              size="sm"
              disabled={!state.can_undo}
              onClick={() => void command('/api/undo')}
            >
              <Undo2 className="h-3.5 w-3.5" />
              撤销
            </Button>
            <Button variant="default" size="sm" onClick={() => void command('/api/save')}>
              保存
            </Button>
            {state.can_finish && (
              <Button variant="secondary" size="sm" onClick={() => setFinishOpen(true)}>
                完成
              </Button>
            )}
          </>
        )}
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

      <AlertDialog open={finishOpen} onOpenChange={setFinishOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>完成并保存机场图？</AlertDialogTitle>
            <AlertDialogDescription>确认后将保存当前修改并结束编辑会话。</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setFinishOpen(false);
                void command('/api/finish');
              }}
            >
              确认完成
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </header>
  );
}
