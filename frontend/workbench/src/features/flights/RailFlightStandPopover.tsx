import { useStandPicker } from './useStandPicker';
import { StandOptionList } from './StandOptionList';
import { shortcutHint } from '@/domain/shortcuts';
import { useFlightFieldUpdateProcess } from './useFlightFieldUpdateProcess';
import { standFieldUpdate } from './flightFieldUpdates';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { IconActionButton, PopoverFooter } from '@/components/ui/workbench-shell';
import { PencilSimple as Pencil } from '@phosphor-icons/react';
import { useState } from 'react';

interface RailFlightStandPopoverProps {
  defaultOpen?: boolean;
  onOpenChange?(open: boolean): void;
  onRestoreFocus?(): void;
  flightKey: string;
  label: string;
  standOptions: string[];
}

export function RailFlightStandPopover({
  defaultOpen = false, onOpenChange, onRestoreFocus,
  flightKey,
  label,
  standOptions,
}: RailFlightStandPopoverProps) {
  const [open, setOpen] = useState(defaultOpen);
  /** null = not yet chosen; '' = empty stand; non-empty = stand ref */
  const [value, setValue] = useState<string | null>(null);
  const process = useFlightFieldUpdateProcess(standFieldUpdate, {
    successMessage: (_result, request) => `已将 ${label} 机位修改为 ${request.value ?? '空机位'}`,
  });
  const saving = process.isPending;

  const picker = useStandPicker({ open, value, standOptions, flightKey });
  const { search, setSearch, showRecommendations, toggleRecommendations } = picker;

  const handleSave = async () => {
    if (value === null || saving) return;
    try {
      await process.saveOne(flightKey, value);
      setOpen(false);
      onOpenChange?.(false);
    } catch {
      // The process reports failure; retain this draft for retry.
    }
  };

  return (
    <Popover
      open={open}
      onOpenChange={nextOpen => {
        setOpen(nextOpen);
        onOpenChange?.(nextOpen);
        if (nextOpen) {
          setValue(null);
          picker.reset();
        }
      }}
    >
      <PopoverTrigger asChild>
        <IconActionButton inline
          size="icon-xs"
          reveal="rail"

          label={`修改 ${label} 机位`}
          tooltip={shortcutHint('stand')}
        >
          <Pencil />
        </IconActionButton>
      </PopoverTrigger>
      {open && (
        <PopoverContent
          onCloseAutoFocus={onRestoreFocus ? event => { event.preventDefault(); onRestoreFocus(); } : undefined}
          side="right"
          align="start"
          role="dialog"
          aria-label={`编辑 ${label} 机位`}
          className="w-64 space-y-3 "
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">修改机位</span>
            <Button variant="outline" size="xs" onClick={() => toggleRecommendations()}>
              {showRecommendations ? '返回机位搜索' : '推荐机位'}
            </Button>
          </div>
          {!showRecommendations && (
            <Input
              autoFocus
              type="search"
              aria-label="搜索可选机位"
              placeholder="搜索机位"
              value={search}
              onChange={event => setSearch(event.target.value)}
            />
          )}
          <StandOptionList picker={picker} value={value === null ? '__unset__' : value || '__empty__'}
            restoreStand={value} onSelect={setValue} />
          <PopoverFooter>
            <Button variant="ghost" size="sm" onClick={() => { setOpen(false); onOpenChange?.(false); }}>
              取消
            </Button>
            <Button variant="default" size="sm" disabled={value === null || saving} onClick={() => void handleSave()}>
              保存
            </Button>
          </PopoverFooter>
        </PopoverContent>
      )}
    </Popover>
  );
}
