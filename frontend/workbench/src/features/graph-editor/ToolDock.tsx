import { shortcutActions } from '@/domain/shortcuts';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { useGraphBusy, useGraphCommands } from '@/features/graph-editor/useGraphCommands';
import { cn } from '@/lib/utils';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { showStatus } from '@/state/notifications/useStatusStore';
import type { EditorTool } from '@/state/workbench/types';
import { Crosshair, Stack as Layers, ArrowsInSimple as Minimize2, PenNib as PenLine, Path as Route, Scissors, Trash as Trash2 } from '@phosphor-icons/react';
import type { ComponentType } from 'react';

const tools: Array<{ key: EditorTool; shortcut: string; label: string; icon: ComponentType<{ className?: string }> }> = [
  { key: 'inspect', shortcut: shortcutActions.toolInspect.key, label: '查看', icon: Crosshair },
  { key: 'split', shortcut: shortcutActions.toolSplit.key, label: '分割点', icon: Scissors },
  { key: 'draw', shortcut: shortcutActions.toolDraw.key, label: '绘制连接', icon: PenLine },
  { key: 'derive', shortcut: shortcutActions.toolDerive.key, label: '来源构造', icon: Route },
  { key: 'collapse', shortcut: shortcutActions.toolCollapse.key, label: '简化拓扑', icon: Minimize2 },
  { key: 'cluster', shortcut: shortcutActions.toolCluster.key, label: '机位分组', icon: Layers },
  { key: 'delete', shortcut: shortcutActions.toolDelete.key, label: '删除', icon: Trash2 },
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

  useKeyboardShortcuts(
    [
      {
        ...shortcutActions.graphUndo, id: 'graphUndo',
        onTrigger: () => {
          if (canUndo && !graphBusy) void runGraphCommand('/api/undo');
        },
      },
      {
        ...shortcutActions.graphSave, id: 'graphSave',
        onTrigger: () => {
          if (!graphBusy) void runGraphCommand('/api/save');
        },
      },
      ...(editorTool !== 'inspect'
        ? [
            {
              key: 'Escape',
              label: '退回查看模式',
              category: '编辑工具',
              onTrigger: () => {
                editorActions.setTool('inspect');
                showStatus(tools[0].label);
                onResetSelection?.();
              },
            },
          ]
        : []),
      ...tools.map(item => ({
        key: item.shortcut,
        label: `切换工具：${item.label}`,
        category: '编辑工具',
        onTrigger: () => {
          editorActions.setTool(item.key);
          showStatus(item.label);
        },
      })),
    ],
    { scope: 'editor', enabled: canEdit, contexts: ['map'] },
  );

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
              title={`${tool.label} (${tool.shortcut})`}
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
                {tool.shortcut}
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
