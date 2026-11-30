import { useEffect } from 'react';
import { Crosshair, GitMerge, Layers, Magnet, PenLine, Route, Scissors, Trash2 } from 'lucide-react';
import type { ComponentType } from 'react';
import { useWorkbench } from '@/app/WorkbenchContext';
import type { EditorTool } from '@/app/WorkbenchContext';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';

const tools: Array<{ key: EditorTool; shortcut: string; label: string; icon: ComponentType<{ className?: string }> }> = [
  { key: 'inspect', shortcut: '1', label: '查看', icon: Crosshair },
  { key: 'split', shortcut: '2', label: '补充分割点', icon: Scissors },
  { key: 'draw', shortcut: '3', label: '直接绘制连接', icon: PenLine },
  { key: 'derive', shortcut: '4', label: '从来源构造', icon: Route },
  { key: 'merge', shortcut: '5', label: '合并重合节点', icon: GitMerge },
  { key: 'snap', shortcut: '6', label: '人工吸附到边', icon: Magnet },
  { key: 'cluster', shortcut: '7', label: '机位聚类', icon: Layers },
  { key: 'delete', shortcut: '8', label: '删除 / 简化', icon: Trash2 },
];

const toolMessages: Record<EditorTool, string> = {
  inspect: '查看模式 · 点击节点或派生边查看详情',
  split: '补充分割点 · 选择边后点击边上或附近切分位置',
  draw: '直接绘制连接 · 选择起点、点击地图添加形状点、再选择终点',
  derive: '从来源构造 · 点击原始来源线（默认整线），可再点选起止区间',
  merge: '合并节点 · 依次选择两个节点',
  snap: '人工吸附 · 先选择节点，再选择目标边',
  cluster: '机位聚类 · 点击多选机位边，或按住 Shift + 拖拽（/开启框选）批量选择',
  delete: '删除 / 简化 · 点击节点或边',
};

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
}

interface ToolDockProps {
  hasDialog?: boolean;
  onResetSelection?(): void;
}

export function ToolDock({ hasDialog = false, onResetSelection }: ToolDockProps) {
  const wb = useWorkbench();
  const canEdit = Boolean(wb.state?.capabilities.can_edit_graph);
  const canUndo = Boolean(wb.state?.can_undo);
  const { busy, tool: activeTool, dispatch, runGraphCommand } = wb;

  useEffect(() => {
    if (!canEdit) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing || isTypingTarget(event.target)) return;
      const mod = event.ctrlKey || event.metaKey;
      if (mod && !event.altKey) {
        if (hasDialog) return;
        const lower = event.key.toLowerCase();
        if (lower === 'z' && !event.shiftKey) {
          if (canUndo && !busy) {
            event.preventDefault();
            void runGraphCommand('/api/undo');
          }
          return;
        }
        if (lower === 's') {
          event.preventDefault();
          if (!busy) void runGraphCommand('/api/save');
          return;
        }
        return;
      }
      if (event.altKey || event.shiftKey) return;
      if (hasDialog) return;
      if (event.key === 'Escape' && !hasDialog) {
        if (activeTool !== 'inspect') {
          event.preventDefault();
          dispatch({ type: 'tool', value: 'inspect' });
          dispatch({ type: 'status', value: toolMessages.inspect });
          onResetSelection?.();
        }
        return;
      }
      const matched = tools.find(item => item.shortcut === event.key);
      if (matched) {
        event.preventDefault();
        dispatch({ type: 'tool', value: matched.key });
        dispatch({ type: 'status', value: toolMessages[matched.key] });
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [canEdit, canUndo, busy, activeTool, hasDialog, dispatch, runGraphCommand, onResetSelection]);

  if (!canEdit) return null;

  return (
    <Card className="absolute left-3.5 top-[62px] z-[800] w-[168px] bg-background/95 p-1.5 shadow-sm backdrop-blur-xs">
      <nav className="flex flex-col gap-0.5" aria-label="编辑工具">
        {tools.map(tool => {
          const Icon = tool.icon;
          const active = wb.tool === tool.key;
          const danger = tool.key === 'delete';
          return (
            <Button
              key={tool.key}
              variant={active && !danger ? 'default' : 'ghost'}
              size="sm"
              title={`${tool.label}（快捷键 ${tool.shortcut}）`}
              className={cn(
                'h-8 w-full justify-start gap-2 px-2.5 text-left text-xs font-normal',
                active && !danger && 'font-medium',
                danger &&
                  (active
                    ? 'bg-red-50 font-medium text-destructive ring-1 ring-inset ring-destructive/30 hover:bg-red-50 hover:text-destructive'
                    : 'text-destructive hover:bg-red-50/70 hover:text-destructive'),
              )}
              onClick={() => {
                wb.dispatch({ type: 'tool', value: tool.key });
                wb.dispatch({ type: 'status', value: toolMessages[tool.key] });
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
      </nav>
    </Card>
  );
}
