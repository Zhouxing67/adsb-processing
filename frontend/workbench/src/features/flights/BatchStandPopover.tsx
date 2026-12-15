import { useState } from 'react';
import { PencilSimple as Pencil } from '@phosphor-icons/react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { RadioGroupItem } from '@/components/ui/radio-group';
import { PopoverFooter } from '@/components/ui/workbench-shell';
import { StandOptionList } from './StandOptionList';
import { useStandPicker } from './useStandPicker';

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
  const [saving, setSaving] = useState(false);

  const picker = useStandPicker({ open, value, standOptions });
  const { search, setSearch } = picker;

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
          picker.reset();
        }
      }}
    >
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled || !selectedCount}>
          <Pencil className="h-3.5 w-3.5" />
          <span>批量修改机位</span>
        </Button>
      </PopoverTrigger>
      {open && (
        <PopoverContent role="dialog" aria-label="批量修改机位" className="w-64 space-y-3 ">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">批量修改机位</span>
            <span className="text-[11px] text-muted-foreground tabular-nums">{selectedCount} 架次</span>
          </div>
          <Input
            type="search"
            aria-label="搜索可选机位"
            placeholder="搜索机位"
            value={search}
            onChange={event => setSearch(event.target.value)}
          />
          <StandOptionList picker={picker} value={value === null ? '__keep__' : value || '__empty__'}
            restoreStand={value}
            previewFor={stand => stand === '__keep__' ? null : stand || null}
            onSelect={stand => setValue(stand === '__keep__' ? null : stand)}>
            <Label className="flex items-center gap-2 px-2 py-1 font-normal"><RadioGroupItem value="__keep__" />保持不变</Label>
          </StandOptionList>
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
