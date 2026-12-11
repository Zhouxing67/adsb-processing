import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';

export function SourceEdgesControl({ checked, count, onChange }: {
  checked: boolean;
  count?: number;
  onChange(checked: boolean): void;
}) {
  return <Label className="flex cursor-pointer items-center justify-between gap-2 rounded px-1.5 py-1 font-normal text-foreground hover:bg-background hover:text-foreground">
    <span className="flex items-center gap-2">
      <Checkbox checked={checked} onCheckedChange={value => onChange(value === true)} />
      <i className="h-0 w-3.5 shrink-0 border-t-2 border-dashed border-accent-teal" />
      <span>来源线</span>
    </span>
    {count !== undefined && <span className="font-mono text-[11px] text-muted-foreground tabular-nums">{count}</span>}
  </Label>;
}
