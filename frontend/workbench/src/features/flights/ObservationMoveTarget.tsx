import { type Ref, useState } from 'react';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

export function ObservationMoveTarget({ inputRef, originalIndex, targetIndex, count, disabled, onPreview, onCommit, onCancel }: {
  inputRef: Ref<HTMLInputElement>;
  originalIndex: number; targetIndex: number | null; count: number; disabled: boolean;
  onPreview(index: number | null): void; onCommit(): void; onCancel(): void;
}) {
  const position = (targetIndex ?? originalIndex) + 1;
  // An invalid draft must remain editable without keeping a previous move alive.
  const [invalidDraft, setInvalidDraft] = useState<string | null>(null);
  const valid = invalidDraft === null && position >= 1 && position <= count;
  return <div className="flex items-center gap-3 text-xs">
    <span className="whitespace-nowrap text-muted-foreground">当前位置 <strong className="font-mono text-foreground">{originalIndex + 1}</strong></span>
    <Label htmlFor="observation-target" className="whitespace-nowrap">目标位置</Label>
    <Input ref={inputRef} id="observation-target" type="number" min={1} max={count} step={1} value={invalidDraft ?? String(position)} disabled={disabled}
      className="w-20 tabular-nums" aria-invalid={!valid}
      onChange={event => {
        const { value, valueAsNumber } = event.currentTarget;
        const accepted = Number.isInteger(valueAsNumber) && valueAsNumber >= 1 && valueAsNumber <= count;
        setInvalidDraft(accepted ? null : value);
        onPreview(accepted ? valueAsNumber - 1 : null);
      }}
      onKeyDown={event => {
        if (event.key !== 'Enter' && event.key !== 'Escape') return;
        event.preventDefault();
        event.stopPropagation();
        if (event.key === 'Escape') { setInvalidDraft(null); onCancel(); }
        else if (valid) onCommit();
      }} />
  </div>;
}
