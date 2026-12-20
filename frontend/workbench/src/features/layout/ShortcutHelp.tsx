import { shortcutDisplay } from '@/domain/shortcuts';
import { useState } from 'react';
import { AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter, AlertDialogCancel } from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { ScrollArea } from '@/components/ui/scroll-area';
import { useHotkeys, useAppHotkeyList, formatForDisplay } from '@tanstack/react-hotkeys';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import { cn } from '@/lib/utils';

function HelpContent({ items }: { items: ReturnType<typeof useAppHotkeyList> }) {
  const groups = new Map<string, Map<string, string>>();
  for (const { appHotkey: item } of items) {
    if (item.id === 'help' || !item.hotkey || !item.meta?.name) continue;
    const category = item.meta.group ?? '导航';
    const actions = groups.get(category) ?? new Map<string, string>();
    actions.set(item.meta.name, formatForDisplay(item.hotkey, shortcutDisplay));
    groups.set(category, actions);
  }
  // Stack sections independently so short groups do not create empty grid rows.
  const columns: Array<Array<[string, Map<string, string>]>> = [[], []];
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
          <dl className="space-y-1">{[...actions].map(([label, key]) => <div key={label} className="grid min-h-8 grid-cols-[minmax(0,1fr)_5.5rem] items-center gap-3">
            <dt className="text-sm leading-5 text-foreground/85">{label}</dt>
            <dd className="flex flex-wrap items-center gap-1">
              <kbd className="inline-flex min-h-6 min-w-6 items-center justify-center rounded border border-border bg-muted/50 px-1.5 font-mono text-xs text-foreground">{key}</kbd>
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
  const items = useAppHotkeyList();
  const [current, setCurrent] = useState<typeof items>([]);
  const openHelp = () => {
    setCurrent(items.filter(item => item.status === 'active'));
    setAll(false);
    setOpen(true);
  };
  useHotkeys([shortcut('help', openHelp)]);
  return (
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
        {open && <HelpContent items={all ? items : current} />}
        <AlertDialogFooter className="items-center border-t border-border bg-muted/20 px-6 py-3 sm:justify-between">
          <span className="text-xs text-muted-foreground">Esc 关闭</span>
          <AlertDialogCancel className="h-8 px-4">关闭</AlertDialogCancel>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
