import { flightDetailOptions } from '@/api/flightQueries';
import { setObservationLocation, useObservationStore } from '@/state/map/useObservationStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { useQuery } from '@tanstack/react-query';
import { ArrowLeft, ArrowUp, ArrowDown, Trash, Crosshair, X } from '@phosphor-icons/react';
import { useEffect, useRef, useState } from 'react';

import { Alert, AlertDescription } from '@/components/ui/alert';
import { MATCH_CONFLICT_LABELS, MATCH_FALLBACK_LABELS, MATCH_STAGE_LABELS } from '@/domain/palette';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { TableActionHead, TableActionCell, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { DataTableContainer, FilterBar, IconActionButton, PaginationFooter, ViewHeader } from '@/components/ui/workbench-shell';

import { ODDetail } from './ODReview';
import { useObservationEditor } from './useObservationEditor';
import { ObservationMoveTarget } from './ObservationMoveTarget';
import { isEditableTarget } from '@/components/ui/keyboard-shortcuts-core';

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
  source_month: '来源月份',
};

function formatObservationCell(column: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  const key = column.toLowerCase();
  if (key.includes('time') && typeof value === 'string') {
    return value.replace('T', ' ').replace(/(?:Z|[+-]\d{2}:\d{2})$/, ' UTC');
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    if (key === 'longitude' || key === 'latitude') {
      return value.toFixed(5);
    }
    if (Number.isInteger(value)) return String(value);
    return Number(value.toFixed(2)).toString();
  }
  return String(value);
}

export function ObservationView({ flightKey, splitView }: ObservationViewProps) {
  const observationLocation = useObservationStore(store => store.location);
  const focusSequence = useObservationStore(store => store.focusSequence);
  const [allFields, setAllFields] = useState(false);
  const tableRef = useRef<HTMLDivElement>(null);
  const detailQuery = useQuery({
    ...flightDetailOptions(flightKey ?? '', allFields),
    enabled: Boolean(flightKey),
  });
  const current = detailQuery.data;
  const editor = useObservationEditor(flightKey ?? '', current, splitView);
  const loading = detailQuery.isFetching;
  const disabled = loading || editor.pending || !current;
  const error = editor.error || (detailQuery.error instanceof Error ? detailQuery.error.message : '');
  useEffect(() => {
    if (editor.selected) {
      tableRef.current?.querySelector(`[data-observation-id="${editor.selected}"]`)?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }
  }, [editor.selected, editor.rows]);
  useEffect(() => {
    if (focusSequence) tableRef.current?.focus({ preventScroll: true });
  }, [focusSequence]);
  const focusTable = () => tableRef.current?.focus({ preventScroll: true });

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
      <Empty><EmptyDescription>{error || '正在加载观测记录…'}</EmptyDescription>
        {error && <Button variant="outline" size="sm" onClick={() => void detailQuery.refetch()}>重试</Button>}
      </Empty>
    </section>
  );

  const diagnostics = current.match.diagnostics;

  const locate = (row: Record<string, unknown>) => {
    const longitude = Number(row.longitude);
    const latitude = Number(row.latitude);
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
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button variant="outline" size="sm" disabled={disabled || editor.dirty} onClick={() => setAllFields(!allFields)}>
            {current.all_fields ? '显示默认字段' : '显示全部字段'}
          </Button>
          {editor.selected && editor.originalIndex >= 0 && <ObservationMoveTarget
            selected={editor.selected} originalIndex={editor.originalIndex} targetIndex={editor.targetIndex}
            count={editor.rows.length} disabled={disabled} onPreview={editor.moveTo}
            onCommit={() => { editor.commit(); focusTable(); }} onCancel={() => { editor.cancel(); focusTable(); }} />}
        </div>
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
            {editor.refreshFailed && <Button variant="outline" size="sm" disabled={disabled} onClick={editor.retryRefresh}>刷新</Button>}
          </Alert>
        )}
      </FilterBar>

      <DataTableContainer loading={loading || editor.pending} className="observations-content">
        <div ref={tableRef} tabIndex={0} role="region" data-shortcut-context="observations" aria-label="观测记录" className="min-h-full outline-none"
          onKeyDown={event => {
            if (isEditableTarget(event.target) || disabled || !editor.selected || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
            if (!['ArrowUp', 'ArrowDown', 'Delete', 'Enter', 'Escape'].includes(event.key)) return;
            event.preventDefault();
            event.stopPropagation();
            if (event.key === 'ArrowUp') editor.move(editor.selected, -1);
            if (event.key === 'ArrowDown') editor.move(editor.selected, 1);
            if (event.key === 'Delete') editor.remove(editor.selected);
            if (event.key === 'Enter') editor.commit();
            if (event.key === 'Escape') editor.cancel();
            focusTable();
          }}>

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
              <TableActionHead>操作</TableActionHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {editor.rows.map((row, index) => (
              <TableRow key={String(row.observation_id)} className="group data-[state=selected]:bg-primary/15 data-[state=selected]:hover:bg-primary/20"
                data-observation-id={String(row.observation_id)}
                data-state={editor.selected === row.observation_id ? 'selected' : undefined}
                onClick={() => { editor.select(String(row.observation_id)); focusTable(); }}>

                {current.observation_columns.map((column, columnIndex) => (
                  <TableCell
                    key={column}
                    className={
                      columnIndex === 0
                        ? 'sticky left-0 z-[1] border-r border-border/60 bg-background tabular-nums group-hover:bg-muted group-data-[state=selected]:bg-primary/15 group-data-[state=selected]:font-bold group-data-[state=selected]:text-primary group-data-[state=selected]:shadow-[inset_3px_0_0_var(--primary)]'
                        : 'tabular-nums'
                    }
                  >
                    {formatObservationCell(column, column === 'record_index' ? index + 1 : row[column])}
                    {columnIndex === 0 && editor.dirty && editor.selected === row.observation_id && <Badge variant="warning" className="ml-2">待保存</Badge>}
                  </TableCell>
                ))}
                <TableActionCell>
                  <div className="flex flex-nowrap items-center gap-0.5" onClick={event => event.stopPropagation()}>
                    <IconActionButton label="前移 (↑)" disabled={disabled || !editor.canMove(String(row.observation_id), -1)}
                      onClick={() => { editor.move(String(row.observation_id), -1); focusTable(); }}>
                      <ArrowUp className="h-3.5 w-3.5" />
                    </IconActionButton>
                    <IconActionButton label="后移 (↓)" disabled={disabled || !editor.canMove(String(row.observation_id), 1)}
                      onClick={() => { editor.move(String(row.observation_id), 1); focusTable(); }}>
                      <ArrowDown className="h-3.5 w-3.5" />
                    </IconActionButton>
                    <IconActionButton label="删除 (Delete)" disabled={disabled}
                      onClick={() => { editor.remove(String(row.observation_id)); focusTable(); }}>
                      <Trash className="h-3.5 w-3.5" />
                    </IconActionButton>
                  <IconActionButton
                    reveal="table"
                    label="在地图中定位"
                    disabled={editor.pending}
                    tooltipSide="left"
                    onClick={() => { editor.select(String(row.observation_id)); locate(row); }}
                  >
                    <Crosshair className="h-3.5 w-3.5" />
                  </IconActionButton>
                  </div>
                </TableActionCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        </div>
      </DataTableContainer>

      <PaginationFooter>
        <span className="text-xs text-muted-foreground tabular-nums">共 {current.observation_total} 条</span>
        {editor.dirty && <div className="flex items-center gap-2">
          <Button size="sm" disabled={disabled} onClick={editor.commit}>保存 (Enter)</Button>
          <Button variant="outline" size="sm" disabled={editor.pending} onClick={editor.cancel}>取消 (Esc)</Button>
        </div>}
      </PaginationFooter>
    </section>
  );
}
