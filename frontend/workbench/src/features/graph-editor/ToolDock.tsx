import { shortcut } from '@/features/shared/inspectionShortcuts';
import { shortcutActions, shortcutHint, type ShortcutAction } from '@/domain/shortcuts';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { useHotkeys } from '@tanstack/react-hotkeys';
import { useGraphBusy, useGraphCommands } from '@/features/graph-editor/useGraphCommands';
import { cn } from '@/lib/utils';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { showStatus } from '@/state/notifications/useStatusStore';
import type { EditorTool } from '@/state/workbench/types';
import { Crosshair, Stack as Layers, ArrowsInSimple as Minimize2, PenNib as PenLine, Path as Route, Scissors, Trash as Trash2 } from '@phosphor-icons/react';
import type { ComponentType } from 'react';

const tools: Array<{ key: EditorTool; shortcut: ShortcutAction; label: string; icon: ComponentType<{ className?: string }> }> = [
  { key: 'inspect', shortcut: 'toolInspect', label: '查看', icon: Crosshair },
  { key: 'split', shortcut: 'toolSplit', label: '分割点', icon: Scissors },
  { key: 'draw', shortcut: 'toolDraw', label: '绘制连接', icon: PenLine },
  { key: 'derive', shortcut: 'toolDerive', label: '来源构造', icon: Route },
  { key: 'collapse', shortcut: 'toolCollapse', label: '简化拓扑', icon: Minimize2 },
  { key: 'cluster', shortcut: 'toolCluster', label: '机位分组', icon: Layers },
  { key: 'delete', shortcut: 'toolDelete', label: '删除', icon: Trash2 },
];

interface ToolDockProps {
  onResetSelection?(): void;
}

export function ToolDock({ onResetSelection }: ToolDockProps) {
  const workbenchState = useWorkbenchState();
  const graphBusy = useGraphBusy();
  const editorTool = useEditorStore(store => store.tool);
  const { runGraphCommand } = useGraphCommands();
  const canEdit = Boolean(workbenchState?.capabilities.can_edit_graph);
  const canUndo = Boolean(workbenchState?.can_undo);

  useHotkeys(canEdit ? [
    shortcut('graphUndo', () => void runGraphCommand('/api/undo'), canUndo && !graphBusy),
    shortcut('graphSave', () => void runGraphCommand('/api/save'), !graphBusy),
    shortcut('back', () => {
      editorActions.setTool('inspect');
      showStatus(tools[0].label);
      onResetSelection?.();
    }, editorTool !== 'inspect'),
    ...tools.map(item => shortcut(item.shortcut, () => {
      editorActions.setTool(item.key);
      showStatus(item.label);
    })),
  ] : []);

  if (!canEdit) return null;

  return (
    <Card surface="floating" className="absolute left-3.5 top-[62px] z-[800] w-[148px] bg-background/95 p-1.5 backdrop-blur-xs">
      <nav className="flex flex-col gap-0.5" aria-label="编辑工具">
        {tools.map(tool => {
          const Icon = tool.icon;
          const active = editorTool === tool.key;
          const danger = tool.key === 'delete';
          return (
            <Button
              key={tool.key}
              variant={active && !danger ? 'default' : 'ghost'}
              size="sm"
              title={shortcutHint(tool.shortcut, tool.label)}
              className={cn(
                'h-8 w-full justify-start gap-2 px-2.5 text-left text-xs font-normal',
                active && !danger && 'font-medium',
                danger &&
                  (active
                    ? 'bg-status-danger-soft font-medium text-status-danger ring-1 ring-inset ring-status-danger-border hover:bg-status-danger-soft hover:text-status-danger'
                    : 'text-status-danger hover:bg-status-danger-soft/70 hover:text-status-danger'),
              )}
              onClick={() => {
                editorActions.setTool(tool.key);
                showStatus(tool.label);
              }}
            >
              <Icon className="h-3.5 w-3.5 shrink-0" />
              <span className="min-w-0 flex-1 truncate">{tool.label}</span>
              <span className={cn('shrink-0 font-mono text-[11px]', active && !danger ? 'opacity-80' : 'opacity-45')}>
                {String(shortcutActions[tool.shortcut].hotkey)}
              </span>
            </Button>
          );
        })}
        <Button variant="ghost" size="sm" active={editorTool === 'routing'} aria-pressed={editorTool === 'routing'}
          onClick={() => { editorActions.setTool('routing'); showStatus('点选滑行道，预览进离港方向'); }}>
          <Route />运行图
        </Button>
      </nav>
    </Card>
  );
}
