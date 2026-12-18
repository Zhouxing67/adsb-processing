import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { roleNames, type Choice } from './routing';

export function RoleSelect({ value, onChange, disabled }: {
  value: Choice | 'mixed'; onChange(value: Choice): void; disabled?: boolean;
}) {
  return <div className="grid gap-1 text-xs text-muted-foreground">
    <span>运行用途</span>
    <Select value={value} disabled={disabled} onValueChange={v => onChange(v as Choice)}>
      <SelectTrigger aria-label="运行用途" className="w-full"><SelectValue /></SelectTrigger>
      <SelectContent>
        {value === 'mixed' && <SelectItem disabled value="mixed">混合</SelectItem>}
        {Object.entries(roleNames).map(([key,label]) => <SelectItem key={key} value={key}>{label}</SelectItem>)}
      </SelectContent>
    </Select>
  </div>;
}
