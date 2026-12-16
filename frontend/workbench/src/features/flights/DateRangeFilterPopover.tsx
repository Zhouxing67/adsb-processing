import { useMemo, useState } from 'react';
import { CalendarBlank as CalendarIcon } from '@phosphor-icons/react';
import { format, isValid, parseISO } from 'date-fns';
import type { DateRange, Matcher } from 'react-day-picker';
import { Button } from '@/components/ui/button';
import { Calendar } from '@/components/ui/calendar';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { buildMonthPresets } from './flightFilterHelpers';

function toDate(value: string): Date | undefined {
  if (!value) return undefined;
  const parsed = parseISO(value);
  return isValid(parsed) ? parsed : undefined;
}

function toIsoDate(value?: Date): string {
  return value && isValid(value) ? format(value, 'yyyy-MM-dd') : '';
}

interface DateRangeFilterPopoverProps {
  start: string;
  end: string;
  minDate: string;
  maxDate: string;
  onChange(start: string, end: string): void;
}

export function DateRangeFilterPopover({
  start,
  end,
  minDate,
  maxDate,
  onChange,
}: DateRangeFilterPopoverProps) {
  const [open, setOpen] = useState(false);
  const [calendarMonth, setCalendarMonth] = useState<Date | undefined>(undefined);
  const minDateObj = useMemo(() => toDate(minDate), [minDate]);
  const maxDateObj = useMemo(() => toDate(maxDate), [maxDate]);
  const monthPresets = useMemo(() => buildMonthPresets(minDate, maxDate), [minDate, maxDate]);
  const disabledDates = useMemo<Matcher[]>(() => {
    const matchers: Matcher[] = [];
    if (minDateObj) matchers.push({ before: minDateObj });
    if (maxDateObj) matchers.push({ after: maxDateObj });
    return matchers;
  }, [minDateObj, maxDateObj]);

  const label =
    start && end
      ? `${start} 至 ${end}`
      : start
        ? `${start} 起`
        : end
          ? `至 ${end}`
          : '选择日期范围';

  return (
    <div className="space-y-1">
      <span className="text-xs text-muted-foreground">日期范围</span>
      <Popover
        open={open}
        onOpenChange={nextOpen => {
          if (nextOpen) setCalendarMonth(toDate(start) ?? minDateObj);
          setOpen(nextOpen);
        }}
      >
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            size="default"
            aria-label="日期范围"
            className="w-full justify-start gap-2 font-normal text-foreground tabular-nums"
          >
            <CalendarIcon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            <span className="truncate">{label}</span>
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" padding="none" className="w-auto">
          {monthPresets.length > 0 && (
            <div className="flex max-w-[260px] flex-wrap gap-1 border-b border-border px-2.5 py-2">
              {monthPresets.map(preset => {
                const active = start === preset.start && end === preset.end;
                return (
                  <Button
                    key={preset.label}
                    variant={active ? 'secondary' : 'ghost'}
                    size="xs"
                    className="tabular-nums"
                    onClick={() => {
                      onChange(preset.start, preset.end);
                      setCalendarMonth(preset.month);
                    }}
                  >
                    {preset.label}
                  </Button>
                );
              })}
            </div>
          )}
          <Calendar
            mode="range"
            month={calendarMonth}
            onMonthChange={setCalendarMonth}
            startMonth={minDateObj}
            endMonth={maxDateObj}
            disabled={disabledDates}
            selected={{ from: toDate(start), to: toDate(end) } as DateRange}
            onSelect={range => onChange(toIsoDate(range?.from), toIsoDate(range?.to))}
          />
          <div className="flex items-center justify-between border-t border-border px-3 py-2">
            <Button variant="ghost" size="sm" onClick={() => onChange('', '')}>
              清空
            </Button>
            <Button variant="default" size="sm" onClick={() => setOpen(false)}>
              确定
            </Button>
          </div>
        </PopoverContent>
      </Popover>
    </div>
  );
}
