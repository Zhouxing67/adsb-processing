import { useEffect, useState } from 'react';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

export function ObservationMoveTarget({ selected, originalIndex, targetIndex, count, disabled, onPreview, onCommit, onCancel }: {
  selected: string; originalIndex: number; targetIndex: number | null; count: number; disabled: boolean;
  onPreview(index: number): void; onCommit(): void; onCancel(): void;
}) {
  const position = (targetIndex ?? originalIndex) + 1;
  const [draft, setDraft] = useState(String(position));
  useEffect(() => { setDraft(String(position)); }, [selected, position]);
  const valid = draft !== '' && Number.isInteger(Number(draft)) && Number(draft) >= 1 && Number(draft) <= count;
  return <div className="flex items-center gap-3 text-xs">
    <span className="whitespace-nowrap text-muted-foreground">当前位置 <strong className="font-mono text-foreground">{originalIndex + 1}</strong></span>
    <Label htmlFor="observation-target" className="whitespace-nowrap">目标位置</Label>
    <Input id="observation-target" type="number" min={1} max={count} step={1} value={draft} disabled={disabled}
      className="w-20 tabular-nums" aria-invalid={!valid}
      onChange={event => {
        const value = event.target.value;
        setDraft(value);
        if (value !== '') onPreview(Number(value) - 1);
      }}
      onKeyDown={event => {
        if (event.key !== 'Enter' && event.key !== 'Escape') return;
        event.preventDefault();
        event.stopPropagation();
        if (event.key === 'Escape') { onCancel(); setDraft(String(originalIndex + 1)); }
        else if (valid) onCommit();
      }} />
  </div>;
}
