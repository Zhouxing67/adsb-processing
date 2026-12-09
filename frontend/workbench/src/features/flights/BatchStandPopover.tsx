import { useEffect, useMemo, useState } from 'react';
import { PencilSimple as Pencil } from '@phosphor-icons/react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { PopoverFooter } from '@/components/ui/workbench-shell';
import { standPreviewActions } from '@/state/flights/useStandPreviewStore';

interface BatchStandPopoverProps {
  selectedCount: number;
  disabled: boolean;
  standOptions: string[];
  onBatchSaveStand(standValue: string | null): Promise<void>;
}

export function BatchStandPopover({
  selectedCount,
  disabled,
  standOptions,
  onBatchSaveStand,
}: BatchStandPopoverProps) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    standPreviewActions.setPreviewStand(value || null);
    return () => standPreviewActions.setPreviewStand(null);
  }, [open, value]);

  const editableStands = useMemo(() => {
    const query = search.trim().toLowerCase();
    const candidates = ['', ...standOptions];
    if (!query) return candidates;
    return candidates.filter(stand => (stand || '空机位').toLowerCase().includes(query));
  }, [search, standOptions]);

  const handleSave = async () => {
    if (saving || value === null) return;
    setSaving(true);
    try {
      await onBatchSaveStand(value.trim() || null);
      setOpen(false);
    } catch {
      // The caller reports the failure; keep this draft open for retry.
    } finally {
      setSaving(false);
    }
  };

  return (
    <Popover
      open={open}
      onOpenChange={nextOpen => {
        setOpen(nextOpen);
        if (nextOpen) {
          setValue(null);
          setSearch('');
        }
      }}
    >
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled || !selectedCount}>
          <Pencil className="h-3.5 w-3.5" />
          <span>批量改机位</span>
        </Button>
      </PopoverTrigger>
      {open && (
        <PopoverContent role="dialog" aria-label="批量修改机位" className="w-64 space-y-2.5 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">批量改机位</span>
            <span className="text-[11px] text-muted-foreground tabular-nums">{selectedCount} 条</span>
          </div>
          <Input
            type="search"
            aria-label="搜索可选机位"
            placeholder="搜索机位"
            value={search}
            onChange={event => setSearch(event.target.value)}
          />
          <ScrollArea className="h-44">
            <RadioGroup
              value={value === null ? '__keep__' : value || '__empty__'}
              onValueChange={next => {
                const resolved = next === '__keep__' ? null : next === '__empty__' ? '' : next;
                setValue(resolved);
                standPreviewActions.setPreviewStand(resolved || null);
              }}
              onMouseLeave={() => standPreviewActions.setPreviewStand(value || null)}
              className="gap-0.5 pr-2"
            >
              <Label className="flex items-center gap-2 px-2 py-1 font-normal"><RadioGroupItem value="__keep__" />保持不变</Label>
              {editableStands.map(stand => {
                const label = stand || '空机位';
                return (
                  <Label
                    key={stand || '__empty'}
                    onMouseEnter={() => standPreviewActions.setPreviewStand(stand || null)}
                    className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal text-foreground hover:bg-accent"
                  >
                    <RadioGroupItem value={stand || '__empty__'} aria-label={label} />
                    <span>{label}</span>
                  </Label>
                );
              })}
            </RadioGroup>
          </ScrollArea>
          <PopoverFooter>
            <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button variant="default" size="sm" disabled={saving || value === null} onClick={() => void handleSave()}>
              保存
            </Button>
          </PopoverFooter>
        </PopoverContent>
      )}
    </Popover>
  );
}
