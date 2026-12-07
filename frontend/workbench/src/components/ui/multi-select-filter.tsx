import * as React from 'react';
import { CaretDown as ChevronDown } from '@phosphor-icons/react';
import { cn } from '@/lib/utils';
import { Badge } from './badge';
import { Button } from './button';
import { Checkbox } from './checkbox';
import { Input } from './input';
import { Label } from './label';
import { Popover, PopoverContent, PopoverTrigger } from './popover';
import { ScrollArea } from './scroll-area';
import { Separator } from './separator';

export interface MultiSelectOption {
  value: string;
  label: string;
  searchText?: string;
}

export interface MultiSelectFilterProps {
  options: readonly MultiSelectOption[];
  value: readonly string[];
  onChange(next: string[]): void;
  placeholder: string;
  searchPlaceholder?: string;
  emptyText?: string;
  ariaLabel?: string;
  className?: string;
  contentClassName?: string;
  disabled?: boolean;
}

/** Searchable multi-select popover button styled to sit inline with Select controls in FilterBar. */
export function MultiSelectFilter({
  options,
  value,
  onChange,
  placeholder,
  searchPlaceholder = '搜索…',
  emptyText = '无匹配选项',
  ariaLabel,
  className,
  contentClassName,
  disabled = false,
}: MultiSelectFilterProps) {
  const [open, setOpen] = React.useState(false);
  const [search, setSearch] = React.useState('');

  const selectedSet = React.useMemo(() => new Set(value), [value]);
  const labelByValue = React.useMemo(() => {
    const map = new Map<string, string>();
    for (const option of options) map.set(option.value, option.label);
    return map;
  }, [options]);

  const visibleOptions = React.useMemo(() => {
    const keyword = search.trim().toLowerCase();
    if (!keyword) return options;
    return options.filter(option =>
      (option.searchText ?? option.label).toLowerCase().includes(keyword),
    );
  }, [options, search]);

  const selectedLabels = React.useMemo(
    () => value.map(item => labelByValue.get(item) ?? (item || placeholder)),
    [value, labelByValue, placeholder],
  );

  const toggleValue = (optionValue: string, checked: boolean) => {
    if (checked) {
      if (selectedSet.has(optionValue)) return;
      onChange([...value, optionValue]);
      return;
    }
    onChange(value.filter(item => item !== optionValue));
  };

  const handleOpenChange = (nextOpen: boolean) => {
    setOpen(nextOpen);
    if (!nextOpen) setSearch('');
  };

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          disabled={disabled}
          aria-label={ariaLabel ?? placeholder}
          title={selectedLabels.length > 0 ? selectedLabels.join('、') : undefined}
          className={cn(
            'h-8 justify-between gap-1.5 px-2.5 font-normal text-foreground shadow-xs',
            className,
          )}
        >
          <span className="flex min-w-0 items-center gap-1 truncate">
            <span className="truncate">
              {selectedLabels.length === 0 ? placeholder : selectedLabels[0]}
            </span>
            {selectedLabels.length > 1 && (
              <Badge variant="secondary" className="h-4 shrink-0 px-1 text-[11px] tabular-nums">
                +{selectedLabels.length - 1}
              </Badge>
            )}
          </span>
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        </Button>
      </PopoverTrigger>
      {open && (
        <PopoverContent align="start" className={cn('w-60 space-y-2 p-2.5', contentClassName)}>
        <Input
          type="search"
          aria-label={searchPlaceholder}
          placeholder={searchPlaceholder}
          value={search}
          onChange={event => setSearch(event.target.value)}
        />
        <ScrollArea className="h-48 rounded-md border border-border bg-muted/40 p-1">
          {visibleOptions.length > 0 ? (
            <div className="space-y-0.5">
              {visibleOptions.map(option => {
                const checked = selectedSet.has(option.value);
                return (
                  <Label
                    key={option.value || '__empty'}
                    className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal text-foreground hover:bg-accent"
                  >
                    <Checkbox
                      aria-label={option.label}
                      checked={checked}
                      onCheckedChange={next => toggleValue(option.value, next === true)}
                    />
                    <span className="truncate">{option.label}</span>
                  </Label>
                );
              })}
            </div>
          ) : (
            <p className="m-0 py-6 text-center text-xs text-muted-foreground">{emptyText}</p>
          )}
        </ScrollArea>
        {value.length > 0 && (
          <>
            <Separator />
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="text-muted-foreground tabular-nums">已选 {value.length} 项</span>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={() => onChange([])}
              >
                清空
              </Button>
            </div>
          </>
        )}
        </PopoverContent>
      )}
    </Popover>
  );
}
