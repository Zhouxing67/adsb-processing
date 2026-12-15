import { isComposingKey } from '@/lib/keyboard';
import { ControlGroup, FilterRow } from '@/components/ui/control-layout';
import { lazy, memo, Suspense, useEffect, useMemo, useState } from 'react';
import { CalendarBlank as CalendarIcon, Funnel as Filter, ArrowCounterClockwise as RotateCcw, MagnifyingGlass as Search, ArrowsClockwise as RefreshCw, X } from '@phosphor-icons/react';
import { format, isValid, parseISO } from 'date-fns';
import type { DateRange } from 'react-day-picker';
import type { FlightCatalogue, StandCluster } from '@/api/types';
import { formatClusterLabel } from '@/domain/features';
import type { FlightFilters } from '@/state/flights/storage';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { IconActionButton, FilterBar, PopoverFooter } from '@/components/ui/workbench-shell';
import {
  DECODED_OD_FILTER_LABELS,
  MATCH_CONFLICT_LABELS,
  MATCH_FAILURE_TYPE_LABELS as failureTypeLabels,
  MATCH_STATUS_LABELS as statusLabels,
  ROUTE_LIBRARY_FILTER_LABELS,
} from '@/domain/palette';
import { toFlightDraft, validateFlightDraft } from './flightFilterHelpers';

const ALL_VALUE = '__all__';

function toDate(value: string): Date | undefined {
  if (!value) return undefined;
  const parsed = parseISO(value);
  return isValid(parsed) ? parsed : undefined;
}

function toIsoDate(value?: Date): string {
  return value && isValid(value) ? format(value, 'yyyy-MM-dd') : '';
}

export interface DraftFilters {
  query: string;
  routeId: string;
  movement: string;
  status: string;
  failureType: string;
  conflictType: FlightFilters['conflictType'];
  decodedOdType: FlightFilters['decodedOdType'];
  clusterIds: number[];
  minimum: string;
  maximum: string;
  stands: string[];
  runways: string[];
  start: string;
  end: string;
  issues: boolean;
  routeLibraryStatus: FlightFilters['routeLibraryStatus'];
  invalidStand: boolean;
}

export interface ActiveFilterChip {
  id: string;
  label: string;
  clear(): void;
}

const Calendar = lazy(async () => ({ default: (await import('@/components/ui/calendar')).Calendar }));

interface FlightFilterBarProps {
  filters: FlightFilters;
  catalogue: FlightCatalogue | null;
  standClusters: StandCluster[];
  issueCount: number;
  advancedActiveCount: number;
  activeChips: ActiveFilterChip[];
  error: string;
  onError(message: string): void;
  onApply(nextFilters: FlightFilters): void;
  onReset(): void;
  onRefresh?(): void;
}

function draftWithDatasetBounds(
  filters: FlightFilters,
  datasetMaxPoints: number | null,
  datasetMinDate: string,
  datasetMaxDate: string,
): DraftFilters {
  const next = toFlightDraft(filters);
  if (next.maximum === '' && datasetMaxPoints !== null) next.maximum = String(datasetMaxPoints);
  if (!next.start && !next.end && datasetMinDate && datasetMaxDate) {
    next.start = datasetMinDate;
    next.end = datasetMaxDate;
  }
  return next;
}

export const FlightFilterBar = memo(function FlightFilterBar({
  filters,
  catalogue,
  standClusters,
  issueCount,
  advancedActiveCount,
  activeChips,
  error,
  onError,
  onApply,
  onReset,
  onRefresh,
}: FlightFilterBarProps) {
  const datasetMaxPoints = catalogue?.dataset_max_points ?? null;
  const datasetMinDate = catalogue?.dataset_min_date ?? '';
  const datasetMaxDate = catalogue?.dataset_max_date ?? '';
  const [draft, setDraft] = useState<DraftFilters>(() =>
    draftWithDatasetBounds(filters, datasetMaxPoints, datasetMinDate, datasetMaxDate),
  );
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [datePickerOpen, setDatePickerOpen] = useState(false);

  useEffect(() => {
    setDraft(draftWithDatasetBounds(filters, datasetMaxPoints, datasetMinDate, datasetMaxDate));
  }, [filters, datasetMaxPoints, datasetMinDate, datasetMaxDate]);

  const handleValidateAndApply = () => {
    const result = validateFlightDraft(draft, catalogue);
    if (result.error || !result.filters) {
      onError(result.error ?? '筛选条件无效');
      return false;
    }
    onApply(result.filters);
    return true;
  };

  const clusterOptions = useMemo(
    () =>
      standClusters.map(cluster => ({
        value: String(cluster.c_id),
        label: formatClusterLabel(cluster),
        searchText: `${formatClusterLabel(cluster)} ${cluster.stand_refs.join(' ')}`,
      })),
    [standClusters],
  );

  const standOptions = useMemo(
    () =>
      ['', ...(catalogue?.stand_options ?? [])].map(stand => ({
        value: stand,
        label: stand || '空机位',
      })),
    [catalogue?.stand_options],
  );

  const runwayOptions = useMemo(
    () =>
      ['', ...(catalogue?.runway_options ?? [])].map(runway => ({
        value: runway,
        label: runway || '空跑道',
      })),
    [catalogue?.runway_options],
  );

  return (
    <FilterBar>
      <FilterRow>
        <div className="relative min-w-[140px] max-w-[200px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input data-table-search
            value={draft.query}
            placeholder="航班号 / ID"
            className="pl-8"
            onChange={event => setDraft(current => ({ ...current, query: event.target.value }))}
            onKeyDown={event => {
              if (isComposingKey(event.nativeEvent)) return;
              if (event.key === 'Enter') handleValidateAndApply();
            }}
          />
        </div>

        <Input
          aria-label="路径 ID 精确搜索"
          value={draft.routeId}
          placeholder="路径 ID"
          className="w-[140px] shrink-0 font-mono tabular-nums"
          onChange={event => setDraft(current => ({ ...current, routeId: event.target.value }))}
          onKeyDown={event => {
            if (isComposingKey(event.nativeEvent)) return;
            if (event.key === 'Enter') handleValidateAndApply();
          }}
        />

        <Select
          value={draft.movement || ALL_VALUE}
          onValueChange={value => setDraft(current => ({ ...current, movement: value === ALL_VALUE ? '' : value }))}
        >
          <SelectTrigger aria-label="进出港" className="w-[104px] shrink-0">
            <SelectValue placeholder="方向" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL_VALUE}>全部方向</SelectItem>
            <SelectItem value="arrival">进港</SelectItem>
            <SelectItem value="departure">离港</SelectItem>
            <SelectItem value="unknown">未知</SelectItem>
          </SelectContent>
        </Select>

        <Select
          value={draft.status || ALL_VALUE}
          onValueChange={value => {
            setDraft(current => ({ ...current, status: value === ALL_VALUE ? '' : value }));
          }}
        >
          <SelectTrigger aria-label="匹配状态" className="w-[104px] shrink-0">
            <SelectValue placeholder="匹配状态" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL_VALUE}>全部状态</SelectItem>
            {Object.entries(statusLabels).map(([key, label]) => (
              <SelectItem key={key} value={key}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select
          value={draft.conflictType || ALL_VALUE}
          onValueChange={value => setDraft(current => ({
            ...current,
            conflictType: value === ALL_VALUE ? '' : value as keyof typeof MATCH_CONFLICT_LABELS,
          }))}
        >
          <SelectTrigger aria-label="标签冲突" className="w-36 shrink-0">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL_VALUE}>标签冲突：不限</SelectItem>
            {Object.entries(MATCH_CONFLICT_LABELS).map(([key, label]) => (
              <SelectItem key={key} value={key}>{label}</SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select
          value={draft.decodedOdType || ALL_VALUE}
          onValueChange={value => setDraft(current => ({
            ...current,
            decodedOdType: value === ALL_VALUE ? '' : value as keyof typeof DECODED_OD_FILTER_LABELS,
          }))}
        >
          <SelectTrigger aria-label="轨迹解码" className="w-36 shrink-0">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL_VALUE}>轨迹解码：不限</SelectItem>
            {Object.entries(DECODED_OD_FILTER_LABELS).map(([key, label]) => (
              <SelectItem key={key} value={key}>{label}</SelectItem>
            ))}
          </SelectContent>
        </Select>

        {(draft.status === 'failed' || Boolean(draft.failureType)) && (
          <Select
            value={draft.failureType || ALL_VALUE}
            onValueChange={value =>
              setDraft(current => ({
                ...current,
                failureType: value === ALL_VALUE ? '' : value,
              }))
            }
          >
            <SelectTrigger aria-label="失败类型" className="w-[126px] shrink-0">
              <SelectValue placeholder="失败类型" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL_VALUE}>全部失败</SelectItem>
              {Object.entries(failureTypeLabels).map(([key, label]) => (
                <SelectItem key={key} value={key}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}

        {standClusters.length > 0 && (
          <MultiSelectFilter
            options={clusterOptions}
            value={draft.clusterIds.map(String)}
            onChange={next => setDraft(current => ({ ...current, clusterIds: next.map(Number) }))}
            placeholder="全部机位组"
            searchPlaceholder="搜索机位组…"
            ariaLabel="机位组"
            className="w-[132px] shrink-0"
          />
        )}

        <MultiSelectFilter
          options={standOptions}
          value={draft.stands}
          onChange={next => setDraft(current => ({ ...current, stands: next }))}
          placeholder="全部机位"
          searchPlaceholder="搜索机位…"
          ariaLabel="机位"
          className="w-[120px] shrink-0"
        />

        <MultiSelectFilter
          options={runwayOptions}
          value={draft.runways}
          onChange={next => setDraft(current => ({ ...current, runways: next }))}
          placeholder="全部跑道"
          searchPlaceholder="搜索跑道…"
          ariaLabel="跑道"
          className="w-[120px] shrink-0"
        />

        <Popover open={advancedOpen} onOpenChange={setAdvancedOpen}>
          <PopoverTrigger asChild>
            <Button variant="outline" size="default" className="shrink-0">
              <Filter className="h-3.5 w-3.5 text-muted-foreground" />
              更多筛选
              {advancedActiveCount > 0 && (
                <Badge variant="default" className="ml-0.5 rounded-full px-1.5 py-0 font-mono text-[11px]">
                  {advancedActiveCount}
                </Badge>
              )}
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-80 space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <Label className="grid gap-1 font-normal">
                <span className="text-muted-foreground">最小观测点数</span>
                <Input
                  type="number"
                  min={0}
                  aria-label="最小观测点数"
                  placeholder="最小值"
                  value={draft.minimum}
                  onChange={event => setDraft(current => ({ ...current, minimum: event.target.value }))}
                  onKeyDown={event => {
                    if (isComposingKey(event.nativeEvent)) return;
                    if (event.key === 'Enter' && handleValidateAndApply()) setAdvancedOpen(false);
                  }}
                />
              </Label>
              <Label className="grid gap-1 font-normal">
                <span className="text-muted-foreground">最大观测点数</span>
                <Input
                  type="number"
                  min={0}
                  aria-label="最大观测点数"
                  placeholder="最大值"
                  value={draft.maximum}
                  onChange={event => setDraft(current => ({ ...current, maximum: event.target.value }))}
                  onKeyDown={event => {
                    if (isComposingKey(event.nativeEvent)) return;
                    if (event.key === 'Enter' && handleValidateAndApply()) setAdvancedOpen(false);
                  }}
                />
              </Label>
            </div>

            <div className="space-y-1">
              <span className="text-xs text-muted-foreground">日期范围</span>
              <Popover open={datePickerOpen} onOpenChange={setDatePickerOpen}>
                <PopoverTrigger asChild>
                  <Button
                    variant="outline"
                    size="default"
                    aria-label="日期范围"
                    className="w-full justify-start gap-2 font-normal text-foreground tabular-nums"
                  >
                    <CalendarIcon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <span className="truncate">
                      {draft.start && draft.end
                        ? `${draft.start} 至 ${draft.end}`
                        : draft.start
                          ? `${draft.start} 起`
                          : draft.end
                            ? `至 ${draft.end}`
                            : '选择日期范围'}
                    </span>
                  </Button>
                </PopoverTrigger>
                <PopoverContent align="start" padding="none" className="w-auto">
                  <Suspense fallback={<div className="grid h-64 w-64 place-items-center"><Spinner /></div>}>
                    <Calendar
                      mode="range"
                      defaultMonth={toDate(draft.start) ?? toDate(catalogue?.dataset_min_date ?? '')}
                      selected={{ from: toDate(draft.start), to: toDate(draft.end) } as DateRange}
                      onSelect={range => {
                        setDraft(current => ({
                          ...current,
                          start: toIsoDate(range?.from),
                          end: toIsoDate(range?.to ?? range?.from),
                        }));
                      }}
                    />
                  </Suspense>
                  <div className="flex items-center justify-between border-t border-border px-3 py-2">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setDraft(current => ({
                          ...current,
                          start: catalogue?.dataset_min_date ?? '',
                          end: catalogue?.dataset_max_date ?? '',
                        }));
                      }}
                    >
                      恢复全部日期
                    </Button>
                    <Button variant="default" size="sm" onClick={() => setDatePickerOpen(false)}>
                      确定
                    </Button>
                  </div>
                </PopoverContent>
              </Popover>
            </div>

            {catalogue && (
              <Label
                className="flex cursor-pointer items-center gap-2 font-normal text-foreground"
                title="仅显示异常归档"
              >
                <Checkbox
                  checked={draft.issues}
                  onCheckedChange={checked => setDraft(current => ({ ...current, issues: checked === true }))}
                />
                <span>异常归档航班（{issueCount}）</span>
              </Label>
            )}

            <div className="space-y-1">
              <span className="text-xs text-muted-foreground">路径库状态</span>
              <Select
                value={draft.routeLibraryStatus || ALL_VALUE}
                onValueChange={value =>
                  setDraft(current => ({
                    ...current,
                    routeLibraryStatus:
                      value === ALL_VALUE ? '' : (value as keyof typeof ROUTE_LIBRARY_FILTER_LABELS),
                  }))
                }
              >
                <SelectTrigger aria-label="路径库状态" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL_VALUE}>不限</SelectItem>
                  {Object.entries(ROUTE_LIBRARY_FILTER_LABELS).map(([key, label]) => (
                    <SelectItem key={key} value={key}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground">
              <Checkbox
                checked={draft.invalidStand}
                onCheckedChange={checked => setDraft(current => ({ ...current, invalidStand: checked === true }))}
              />
              <span>非图内或多值机位</span>
            </Label>

            <PopoverFooter>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  onReset();
                  setAdvancedOpen(false);
                }}
              >
                重置
              </Button>
              <Button
                variant="default"
                size="sm"
                onClick={() => {
                  if (handleValidateAndApply()) setAdvancedOpen(false);
                }}
              >
                应用
              </Button>
            </PopoverFooter>
          </PopoverContent>
        </Popover>

        <ControlGroup wrap={false}>
          <Button variant="default" size="default" className="shrink-0" onClick={handleValidateAndApply}>
            过滤
          </Button>
          {onRefresh && <IconActionButton label="刷新航班列表" onClick={onRefresh}><RefreshCw className="h-3.5 w-3.5" /></IconActionButton>}
        </ControlGroup>
      </FilterRow>

      {activeChips.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          {activeChips.map(chip => (
            <Badge key={chip.id} variant="outline" className="gap-1 bg-background pr-1 text-[11px] font-normal">
              <span>{chip.label}</span>
              <IconActionButton
                variant="ghost"
                size="icon-xs"
                label={`移除筛选 ${chip.label}`}
                className="h-3.5 w-3.5 rounded-sm text-muted-foreground hover:text-foreground [&_svg]:size-2.5"
                onClick={chip.clear}
              >
                <X />
              </IconActionButton>
            </Badge>
          ))}
          <Button variant="ghost" size="xs" className="h-5 px-1.5 text-[11px] text-muted-foreground" onClick={onReset}>
            <RotateCcw className="h-3 w-3" />
            重置
          </Button>
        </div>
      )}

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
    </FilterBar>
  );
});
