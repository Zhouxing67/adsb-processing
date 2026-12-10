import { useState, useSyncExternalStore } from 'react';
import { Keyboard } from '@phosphor-icons/react';
import { AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter, AlertDialogCancel } from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { ScrollArea } from '@/components/ui/scroll-area';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { globalShortcutRegistry } from '@/components/ui/keyboard-shortcuts-core';
import { shortcutActions, shortcutHint, shortcutKeyText } from '@/domain/shortcuts';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import { cn } from '@/lib/utils';

function helpGroup(id: string | undefined, category: string | undefined) {
  if (['all', 'restore', 'focus', 'pin', 'pinPage', 'trajectory', 'path', 'compare', 'related', 'observationNumbers'].includes(id ?? '')) return '地图查看';
  if (['verify', 'reject', 'verifyNext', 'rejectNext', 'issue', 'stand', 'match'].includes(id ?? '')) return '审校处理';
  if (category === '机位修改') return '机位标记';
  if (category === '图编辑' || category === '编辑工具') return '图编辑';
  if (category === '确认面板') return '面板操作';
  return '导航';
}

function HelpContent({ all }: { all: boolean }) {
  useSyncExternalStore(globalShortcutRegistry.subscribe, globalShortcutRegistry.getVersion);
  const active = globalShortcutRegistry.getActiveShortcuts().filter(binding => binding.scope !== 'modal' && binding.label);
  const items = all ? Object.entries(shortcutActions).map(([id, binding]) => ({ ...binding, id })) : active;
  const groups = new Map<string, Map<string, string[]>>();
  for (const item of items) {
    if (item.id === 'help') continue;
    const category = helpGroup(item.id, item.category);
    const actions = groups.get(category) ?? new Map<string, string[]>();
    const keys = actions.get(item.label ?? '') ?? [];
    const key = shortcutKeyText(item);
    if (!keys.includes(key)) keys.push(key);
    actions.set(item.label ?? '', keys); groups.set(category, actions);
  }
  // Stack sections independently so short groups do not create empty grid rows.
  const columns: Array<Array<[string, Map<string, string[]>]>> = [[], []];
  const heights = [0, 0];
  for (const name of ['导航', '地图查看', '审校处理', '机位标记', '图编辑', '面板操作']) {
    const actions = groups.get(name);
    if (!actions?.size) continue;
    const column = heights[0] <= heights[1] ? 0 : 1;
    columns[column].push([name, actions]);
    heights[column] += actions.size + 2;
  }
  return <ScrollArea className="max-h-[60vh] [&_[data-radix-scroll-area-viewport]]:max-h-[60vh]">
    <div className="grid gap-7 px-6 pb-6 sm:grid-cols-2 sm:gap-8">
      {columns.map((sections, index) => <div key={index} className="space-y-6">
        {sections.map(([category, actions]) => <section key={category}>
          <h3 className="mb-2 border-b border-border pb-2 text-sm font-semibold text-foreground">{category}</h3>
          <dl className="space-y-1">{[...actions].map(([label, keys]) => <div key={label} className="grid min-h-8 grid-cols-[minmax(0,1fr)_5.5rem] items-center gap-3">
            <dt className="text-sm leading-5 text-foreground/85">{label}</dt>
            <dd className="flex flex-wrap items-center gap-1">
              {keys.map((key, keyIndex) => <span key={key} className="inline-flex items-center gap-1">
                {keyIndex > 0 && <span className="text-xs text-muted-foreground">/</span>}
                <kbd className="inline-flex min-h-6 min-w-6 items-center justify-center rounded border border-border bg-muted/50 px-1.5 font-mono text-xs text-foreground">{key}</kbd>
              </span>)}
            </dd>
          </div>)}</dl>
        </section>)}
      </div>)}
    </div>
  </ScrollArea>;
}

export function ShortcutHelp() {
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const openHelp = () => { setAll(false); setOpen(true); };
  useKeyboardShortcuts([shortcut('help', openHelp)], { scope: 'global' });
  useKeyboardShortcuts([{ key: 'Escape', label: '关闭快捷键', allowInInput: true, onTrigger: () => setOpen(false) }], { scope: 'modal', enabled: open });
  return <>
    <IconActionButton label="快捷键" tooltip={shortcutHint('help')} onClick={openHelp}><Keyboard className="h-4 w-4" /></IconActionButton>
    <AlertDialog open={open} onOpenChange={setOpen}>
      <AlertDialogContent className="max-w-2xl gap-0 overflow-hidden p-0">
        <AlertDialogHeader className="flex-row items-center justify-between space-y-0 px-6 py-5">
          <AlertDialogTitle className="text-lg font-semibold">快捷键</AlertDialogTitle>
          <AlertDialogDescription className="sr-only">查看当前场景或全部快捷键。</AlertDialogDescription>
          <div role="group" aria-label="快捷键范围" className="flex rounded-md bg-muted p-0.5">
            {[false, true].map(value => <Button key={String(value)} size="xs" variant="ghost" aria-pressed={all === value}
              className={cn('h-7 px-3 text-xs', all === value ? 'bg-background text-foreground' : 'text-muted-foreground')}
              onClick={() => setAll(value)}>{value ? '全部' : '当前场景'}</Button>)}
          </div>
        </AlertDialogHeader>
        {open && <HelpContent all={all} />}
        <AlertDialogFooter className="items-center border-t border-border bg-muted/20 px-6 py-3 sm:justify-between">
          <span className="text-xs text-muted-foreground">Esc 关闭</span>
          <AlertDialogCancel className="h-8 px-4">关闭</AlertDialogCancel>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </>;
}
