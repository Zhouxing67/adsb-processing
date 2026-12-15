import { useStandPicker } from './useStandPicker';
import { StandOptionList } from './StandOptionList';
import { useState } from 'react';
import type { FlightItem } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { InlineEditTrigger, PopoverFooter } from '@/components/ui/workbench-shell';

interface StandEditorCellProps {
  item: FlightItem;
  standOptions: string[];
  onSave(flightKey: string, standValue: string | null): Promise<void>;
}

export function StandEditorCell({ item, standOptions, onSave }: StandEditorCellProps) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState(item.stand_position ?? '');
  const [saving, setSaving] = useState(false);

  const picker = useStandPicker({ open, value, standOptions, flightKey: item.flight_key });
  const { search, setSearch, showRecommendations, toggleRecommendations } = picker;

  const handleSave = async () => {
    if (saving) return;
    setSaving(true);
    try {
      await onSave(item.flight_key, value.trim() || null);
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
          setValue(item.stand_position ?? '');
          picker.reset();
        }
      }}
    >
      <PopoverTrigger asChild>
        <InlineEditTrigger
          className={
            item.stand_position
              ? 'stand-edit-trigger'
              : 'stand-edit-trigger text-muted-foreground hover:text-foreground'
          }
          title="修改机位"
        >
          {item.stand_position || '选择机位'}
        </InlineEditTrigger>
      </PopoverTrigger>
      {open && (
        <PopoverContent
          role="dialog"
          aria-label={`编辑 ${item.flight_id} 机位`}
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
          <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>
            取消
          </Button>
          <Button variant="default" size="sm" disabled={saving} onClick={() => void handleSave()}>
            保存
          </Button>
        </PopoverFooter>
        </PopoverContent>
      )}
    </Popover>
  );
}
