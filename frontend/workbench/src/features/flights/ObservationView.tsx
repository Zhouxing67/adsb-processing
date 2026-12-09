import { flightDetailOptions } from '@/api/flightQueries';
import { setObservationLocation, useObservationStore } from '@/state/map/useObservationStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Crosshair, X } from '@phosphor-icons/react';
import { useEffect, useRef, useState } from 'react';

import { Alert, AlertDescription } from '@/components/ui/alert';
import { MATCH_CONFLICT_LABELS, MATCH_FALLBACK_LABELS, MATCH_STAGE_LABELS } from '@/domain/palette';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { DataTableContainer, FilterBar, IconActionButton, PaginationFooter, ViewHeader } from '@/components/ui/workbench-shell';

import { ODDetail } from './ODReview';

interface ObservationViewProps {
  flightKey: string | null;
  splitView: boolean;
}

const COLUMN_LABELS: Record<string, string> = {
  record_index: '序号',
  timestamp: '时间',
  longitude: '经度',
  latitude: '纬度',
  altitude: '高度',
  groundspeed: '地速',
  track: '航向',
  vertical_rate: '垂直速度',
  icao24: 'ICAO24',
  callsign: '呼号',
  flight_id: '航班 ID',
  flight_number: '航班号',
  onground: '接地',
};

function formatObservationCell(column: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  const key = column.toLowerCase();
  if (key.includes('time') && typeof value === 'string') {
    return value.replace('T', ' ').replace(/(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/, '');
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    if (key === 'longitude' || key === 'lon' || key === 'latitude' || key === 'lat') {
      return value.toFixed(5);
    }
    if (Number.isInteger(value)) return String(value);
    return Number(value.toFixed(2)).toString();
  }
  return String(value);
}

export function ObservationView({ flightKey, splitView }: ObservationViewProps) {
  const observationLocation = useObservationStore(store => store.location);
  const [page, setPage] = useState(1);
  const [allFields, setAllFields] = useState(false);
  const client = useQueryClient();
  const options = flightDetailOptions(flightKey ?? '', page, allFields);
  const lastSuccessfulKey = useRef(options.queryKey);
  const detailQuery = useQuery({
    ...options,
    enabled: Boolean(flightKey),
    placeholderData: keepPreviousData,
  });
  // Keep the last readable page on failure without copying server data into local state.
  useEffect(() => {
    if (detailQuery.isSuccess && !detailQuery.isPlaceholderData) lastSuccessfulKey.current = options.queryKey;
  }, [detailQuery.isSuccess, detailQuery.isPlaceholderData, options.queryKey]);
  const current = detailQuery.data ?? client.getQueryData(lastSuccessfulKey.current);
  const loading = detailQuery.isFetching;
  const error = detailQuery.error instanceof Error ? detailQuery.error.message : '';

  if (!flightKey) {
    return (
      <section className="main-view observations-view absolute inset-0 flex h-full w-full items-center justify-center bg-background">
        <Empty>
          <EmptyDescription>请从航班目录打开详情。</EmptyDescription>
        </Empty>
      </section>
    );
  }
  if (!current) return (
    <section className="grid h-full place-items-center">
      <Empty><EmptyDescription>{error || '正在加载观测记录…'}</EmptyDescription></Empty>
    </section>
  );

  const diagnostics = current.match.diagnostics;
  const load = (nextPage: number, expanded = current.all_fields) => {
    if (nextPage === page && expanded === allFields) {
      void detailQuery.refetch();
      return;
    }
    setPage(nextPage);
    setAllFields(expanded);
  };

  const locate = (row: Record<string, unknown>) => {
    const find = (...names: string[]) => {
      const key = Object.keys(row).find(item => names.includes(item.toLowerCase()));
      return key ? row[key] : undefined;
    };
    const longitude = Number(find('longitude', 'lon'));
    const latitude = Number(find('latitude', 'lat'));
    if (Number.isFinite(longitude) && Number.isFinite(latitude)) {
      setObservationLocation({ value: [latitude, longitude], preserveView: splitView });
    }
  };

  return (
    <section className="main-view observations-view absolute inset-0 flex h-full w-full min-h-0 min-w-0 flex-col overflow-hidden bg-background">
      <ViewHeader className="gap-3">
        <Button variant="outline" size="sm" onClick={() => navigateTo('flights')}>
          <ArrowLeft className="h-3.5 w-3.5" />
          航班列表
        </Button>
        <div className="flex min-w-0 flex-1 items-baseline gap-2">
          <h2 className="m-0 truncate text-[15px] font-semibold text-foreground">
            {current.summary.flight_number || current.summary.flight_id}
          </h2>
          <span className="text-xs text-muted-foreground tabular-nums">{current.observation_total} 个观测点</span>
        </div>
        <Button
          variant="outline"
          size="sm"
          disabled={!observationLocation}
          onClick={() => setObservationLocation({ value: null, preserveView: splitView })}
        >
          <X className="h-3.5 w-3.5" />
          清除定位点
        </Button>
      </ViewHeader>

      <ODDetail key={current.summary.flight_key} flightKey={current.summary.flight_key}
        movement={current.summary.movement_type} candidates={current.summary.od_candidates ?? []} splitView={splitView} />
      {diagnostics && (
        <div className="flex flex-wrap items-center gap-2 px-3 py-1 text-xs text-muted-foreground">
          {diagnostics.stage && <Badge variant="secondary">{MATCH_STAGE_LABELS[diagnostics.stage]}</Badge>}
          {diagnostics.phase1_result !== 'accepted' && diagnostics.phase1_result !== 'label_conflict' && (
            <span>{MATCH_FALLBACK_LABELS[diagnostics.phase1_result]}</span>
          )}
          {diagnostics.conflicts.map(field => (
            <span key={field} className="inline-flex items-center gap-2">
              <Badge variant="warning">{MATCH_CONFLICT_LABELS[field]}</Badge>
              <span>轨迹 {field === 'stand' ? diagnostics.stand : diagnostics.runways.join('/') || '—'}
              </span>
              <span>上报 {field === 'stand' ? diagnostics.reported_stand : diagnostics.reported_runway}</span>
            </span>
          ))}
        </div>
      )}

      <FilterBar className="py-2">
        <div className="flex items-center justify-between gap-2">
          <Button variant="outline" size="sm" disabled={loading} onClick={() => load(1, !current.all_fields)}>
            {current.all_fields ? '显示默认字段' : '显示全部字段'}
          </Button>
        </div>
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
      </FilterBar>

      <DataTableContainer loading={loading} className="observations-content">
        <Table className="min-w-[680px]">
          <TableHeader>
            <TableRow className="bg-muted hover:bg-muted">
              {current.observation_columns.map((column, columnIndex) => (
                <TableHead
                  key={column}
                  className={columnIndex === 0 ? 'left-0 z-[3] border-r border-border/70' : undefined}
                >
                  {COLUMN_LABELS[column.toLowerCase()] ?? column}
                </TableHead>
              ))}
              <TableHead className="right-0 z-[3] border-l border-border/70">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {current.observations.map((row, index) => (
              <TableRow key={index} className="group">
                {current.observation_columns.map((column, columnIndex) => (
                  <TableCell
                    key={column}
                    className={
                      columnIndex === 0
                        ? 'sticky left-0 z-[1] border-r border-border/60 bg-background tabular-nums group-hover:bg-muted'
                        : 'tabular-nums'
                    }
                  >
                    {formatObservationCell(column, row[column])}
                  </TableCell>
                ))}
                <TableCell className="sticky right-0 z-[1] border-l border-border/60 bg-background group-hover:bg-muted">
                  <IconActionButton
                    reveal="table"
                    label="在地图中定位"
                    tooltipSide="left"
                    onClick={() => locate(row)}
                  >
                    <Crosshair className="h-3.5 w-3.5" />
                  </IconActionButton>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </DataTableContainer>

      <PaginationFooter>
        <span className="text-xs text-muted-foreground tabular-nums">
          共 {current.observation_total} 条，第 {current.observation_page || 0} / {current.observation_pages} 页
        </span>
        <div className="flex items-center gap-1.5">
          <Button
            variant="outline"
            size="sm"
            disabled={loading || current.observation_page <= 1}
            onClick={() => void load(current.observation_page - 1)}
          >
            上一页
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={loading || current.observation_page >= current.observation_pages}
            onClick={() => void load(current.observation_page + 1)}
          >
            下一页
          </Button>
        </div>
      </PaginationFooter>
    </section>
  );
}
