import { useMemo } from 'react';
import { ArrowsClockwise as RefreshCw, ArrowCounterClockwise as RotateCcw, MagnifyingGlass as Search } from '@phosphor-icons/react';
import type { RouteList, StandCluster } from '@/api/types';
import { formatClusterLabel } from '@/domain/features';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Toggle } from '@/components/ui/toggle';
import { IconActionButton, FilterBar } from '@/components/ui/workbench-shell';
import { ROUTE_STATUS_LABELS as statusLabels } from '@/domain/palette';
import { cn } from '@/lib/utils';

export const ALL_VALUE = '__all__';
export const STATUS_ORDER = ['candidate', 'verified', 'rejected', 'manual'] as const;

export interface RouteFilters {
  query: string;
  movement: string;
  clusterIds: number[];
  stands: string[];
  runways: string[];
  runwayInterfaceNodes: string[];
  status: string;
  allGraphs: boolean;
}

export const defaultRouteFilters: RouteFilters = {
  query: '',
  movement: '',
  clusterIds: [],
  stands: [],
  runways: [],
  runwayInterfaceNodes: [],
  status: '',
  allGraphs: false,
};

interface RouteFilterBarProps {
  draft: RouteFilters;
  filters: RouteFilters;
  data: RouteList | null;
  standClusters: StandCluster[];
  totalAllStatuses: number;
  loading: boolean;
  error: string;
  onDraftChange(updater: (current: RouteFilters) => RouteFilters): void;
  onImmediatePatch(patch: Partial<RouteFilters>): void;
  onApply(): void;
  onReset(): void;
  onRefresh(): void;
}

export function RouteFilterBar({
  draft,
  filters,
  data,
  standClusters,
  totalAllStatuses,
  loading,
  error,
  onDraftChange,
  onImmediatePatch,
  onApply,
  onReset,
  onRefresh,
}: RouteFilterBarProps) {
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
    () => (data?.stand_options ?? []).map(stand => ({ value: stand, label: stand })),
    [data?.stand_options],
  );

  const runwayOptions = useMemo(
    () => (data?.runway_options ?? []).map(rwy => ({ value: rwy, label: rwy })),
    [data?.runway_options],
  );

  const runwayInterfaceOptions = useMemo(
    () => (data?.runway_interface_options ?? []).map(node => ({ value: node, label: node })),
    [data?.runway_interface_options],
  );

  return (
    <FilterBar>
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[160px] max-w-[280px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="搜索路径库"
            placeholder="搜索机位、跑道、路径 ID 或备注…"
            className="pl-8"
            value={draft.query}
            onChange={event => onDraftChange(current => ({ ...current, query: event.target.value }))}
            onKeyDown={event => {
              if (event.key === 'Enter') onApply();
            }}
          />
        </div>

        <Select
          value={draft.movement || ALL_VALUE}
          onValueChange={value => onImmediatePatch({ movement: value === ALL_VALUE ? '' : value })}
        >
          <SelectTrigger aria-label="路径进出港" className="w-[104px] shrink-0">
            <SelectValue placeholder="进出港" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL_VALUE}>全部方向</SelectItem>
            <SelectItem value="departure">离港</SelectItem>
            <SelectItem value="arrival">进港</SelectItem>
          </SelectContent>
        </Select>

        {standClusters.length > 0 && (
          <MultiSelectFilter
            options={clusterOptions}
            value={draft.clusterIds.map(String)}
            onChange={next => onImmediatePatch({ clusterIds: next.map(Number) })}
            placeholder="全部机位类"
            searchPlaceholder="搜索机位类…"
            ariaLabel="路径机位类"
            className="w-[132px] shrink-0"
          />
        )}

        <MultiSelectFilter
          options={standOptions}
          value={draft.stands}
          onChange={next => onImmediatePatch({ stands: next })}
          placeholder="全部机位"
          searchPlaceholder="搜索机位…"
          ariaLabel="路径机位"
          className="w-[120px] shrink-0"
        />

        <MultiSelectFilter
          options={runwayOptions}
          value={draft.runways}
          onChange={next => onImmediatePatch({ runways: next })}
          placeholder="全部跑道"
          searchPlaceholder="搜索跑道…"
          ariaLabel="路径跑道"
          className="w-[120px] shrink-0"
        />

        <MultiSelectFilter
          options={runwayInterfaceOptions}
          value={draft.runwayInterfaceNodes}
          onChange={next => onImmediatePatch({ runwayInterfaceNodes: next })}
          placeholder="全部跑道口"
          searchPlaceholder="搜索跑道口 ID…"
          ariaLabel="跑道口 ID"
          className="w-[136px] shrink-0"
        />

        <Button variant="default" size="default" className="shrink-0" onClick={onApply}>
          过滤
        </Button>
        <IconActionButton variant="ghost" size="icon" className="shrink-0 text-muted-foreground hover:text-foreground" label="重置筛选" onClick={onReset}>
          <RotateCcw className="h-3.5 w-3.5" />
        </IconActionButton>
        <IconActionButton
          variant="ghost"
          size="icon"
          className="shrink-0 text-muted-foreground hover:text-foreground"
          label="刷新路径库"
          disabled={loading}
          onClick={onRefresh}
        >
          <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
        </IconActionButton>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="inline-flex flex-wrap items-center gap-0.5 rounded-md border border-border/80 bg-background/70 p-0.5">
          <Toggle
            size="sm"
            pressed={filters.status === ''}
            className={cn(
              'h-6 gap-1.5 rounded-sm px-2 text-xs font-normal',
              filters.status === ''
                ? 'bg-primary font-medium text-primary-foreground shadow-2xs hover:bg-primary hover:text-primary-foreground'
                : 'bg-transparent text-muted-foreground hover:bg-muted hover:text-foreground',
            )}
            onClick={() => onImmediatePatch({ status: '' })}
          >
            <span>全部</span>
            <span className="font-mono text-[11px] tabular-nums opacity-80">{totalAllStatuses}</span>
          </Toggle>
          {STATUS_ORDER.map(status => {
            const active = filters.status === status;
            const dotClass =
              status === 'verified' || status === 'manual'
                ? 'bg-status-success'
                : status === 'rejected'
                  ? 'bg-status-danger'
                  : 'bg-muted-foreground/50';
            return (
              <Toggle
                key={status}
                size="sm"
                pressed={active}
                className={cn(
                  'h-6 gap-1.5 rounded-sm px-2 text-xs font-normal',
                  active
                    ? 'bg-primary font-medium text-primary-foreground shadow-2xs hover:bg-primary hover:text-primary-foreground'
                    : 'bg-transparent text-muted-foreground hover:bg-muted hover:text-foreground',
                )}
                onClick={() => onImmediatePatch({ status })}
              >
                <span
                  aria-hidden="true"
                  className={cn('h-1.5 w-1.5 rounded-full', active ? 'bg-primary-foreground' : dotClass)}
                />
                <span>{statusLabels[status]}</span>
                <span className="font-mono text-[11px] tabular-nums opacity-80">
                  {data?.status_counts[status] ?? 0}
                </span>
              </Toggle>
            );
          })}
        </div>

        <Label className="flex cursor-pointer items-center gap-1.5 font-normal text-muted-foreground hover:text-foreground">
          <Checkbox
            checked={filters.allGraphs}
            onCheckedChange={checked => onImmediatePatch({ allGraphs: checked === true })}
          />
          <span>显示全部图版本</span>
        </Label>
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
    </FilterBar>
  );
}
