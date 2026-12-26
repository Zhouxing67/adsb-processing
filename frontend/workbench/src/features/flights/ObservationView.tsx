import { shortcutHint } from '@/domain/shortcuts';
import { flightDetailOptions } from '@/api/flightQueries';
import { toggleObservationNumbers, useObservationStore } from '@/state/map/useObservationStore';
import { useHotkeys } from '@tanstack/react-hotkeys';
import { rowNavigation, shortcut } from '@/features/shared/inspectionShortcuts';
import { useQuery } from '@tanstack/react-query';
import { Check, Trash, X } from '@phosphor-icons/react';
import { createPortal } from 'react-dom';
import { useEffect, useRef } from 'react';

import { Alert, AlertDescription } from '@/components/ui/alert';
import { observationGroupKey } from '@/domain/observations';
import { formatFlightLabel } from '@/domain/features';
import { MATCH_CONFLICT_LABELS, MATCH_FALLBACK_LABELS, MATCH_STAGE_LABELS } from '@/domain/palette';
import { StatusBadge } from '@/components/ui/status-badge';
import { FilterRow, FloatingToolbar, SegmentedFilter, SegmentedFilterItem, ToolbarSeparator } from '@/components/ui/control-layout';
import { DetailViewHeader } from '@/features/shared/TableSubview';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { TableActionHead, TableActionCell, TableActions, type TableCellKind, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { DataTableContainer, FilterBar, IconActionButton, PaginationFooter } from '@/components/ui/workbench-shell';

import { useObservationEditor } from './useObservationEditor';
import { ObservationMoveTarget } from './ObservationMoveTarget';
import { SurfaceDetailsButton } from './SurfaceDetailsButton';

interface ObservationViewProps {
  mapAnchor?: HTMLDivElement | null;
  backLabel: string;
  flightKey: string;
  onClose(): void;
}

const COLUMN_LABELS: Record<string, string> = {
  record_index: '序号',
  record_count: '记录数',
  timestamp: '时间 (UTC)',
  longitude: '经度',
  latitude: '纬度',
  altitude: '高度',
  groundspeed: '地速 (kt)',
  track: '航向',
  vertical_rate: '垂直速度',
  source_month: '来源月份',
};

// Expanded fields are classified by their actual values, without changing formats.
function observationColumnKind(column: string, rows: Record<string, unknown>[]): TableCellKind {
  const key = column.toLowerCase();
  if (key === 'record_index') return 'sequence';
  if (key.includes('time')) return 'time';
  if (['longitude', 'latitude', 'altitude', 'groundspeed', 'track', 'vertical_rate'].includes(key)) return 'numeric';
  const sample = rows.find(row => row[column] !== null && row[column] !== undefined && row[column] !== '')?.[column];
  return typeof sample === 'number' ? 'numeric' : 'text';
}

function observationDate(rows: Record<string, unknown>[]) {
  let date = '';
  for (const { timestamp } of rows) {
    if (timestamp == null) continue;
    if (typeof timestamp !== 'string' || !/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+]00:00)$/.test(timestamp)) return '';
    const day = timestamp.slice(0, 10);
    if (date && day !== date) return '';
    date = day;
  }
  return date;
}

function formatObservationCell(column: string, value: unknown, date: string): string {
  if (value === null || value === undefined || value === '') return '—';
  const key = column.toLowerCase();
  if (key === 'timestamp' && typeof value === 'string') {
    const utc = value.replace(/(?:Z|[+]00:00)$/, '');
    return date ? utc.slice(11) : utc.replace('T', ' ');
  }
  if (key.includes('time') && typeof value === 'string') {
    return value.replace('T', ' ').replace(/(?:Z|[+-]00:00)$/, ' UTC');
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    if (key === 'longitude' || key === 'latitude') {
      return value.toFixed(5);
    }
    if (key === 'groundspeed' || key === 'track') {
      return value.toFixed(1);
    }
    if (Number.isInteger(value)) return String(value);
    return Number(value.toFixed(2)).toString();
  }
  return String(value);
}

export function ObservationView({ flightKey, onClose, backLabel, mapAnchor }: ObservationViewProps) {
  const focusRequest = useObservationStore(store => store.focusRequest);
  const raw = useObservationStore(store => store.raw);
  const targetRef = useRef<HTMLInputElement>(null);
  const anchor = focusRequest?.source === 'map' ? mapAnchor : null;
  const handledFocus = useRef<{ request: typeof focusRequest; element: HTMLElement } | null>(null);
  const tableRef = useRef<HTMLDivElement>(null);
  const detailQuery = useQuery(flightDetailOptions(flightKey, raw));
  const current = detailQuery.data;
  const editor = useObservationEditor(flightKey, current);
  const loading = detailQuery.isFetching;
  const disabled = loading || editor.pending || !current;
  const error = editor.error || (detailQuery.error instanceof Error ? detailQuery.error.message : '');
  useEffect(() => {
    if (editor.selected) {
      tableRef.current?.querySelector(`[data-observation-id="${editor.selected}"]`)?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }
  }, [editor.selected, editor.rows]);
  useEffect(() => {
    // Only explicit table/map picks request focus. Keyboard stepping stays on the table.
    const element = targetRef.current ?? tableRef.current;
    if (!focusRequest || disabled || !element) return;
    if (handledFocus.current?.request === focusRequest && handledFocus.current.element === element) return;
    handledFocus.current = { request: focusRequest, element };
    element.focus({ preventScroll: true });
    targetRef.current?.select();
  }, [focusRequest, disabled, anchor]);
  const focusTable = () => tableRef.current?.focus({ preventScroll: true });

  const selectAt = (index: number) => {
    const row = editor.rows[index];
    if (row) {
      editor.select(String(row.observation_id));
      focusTable();
    }
  };
  const canStep = !disabled && !editor.dirty;
  useHotkeys([
    shortcut('observationNumbers', toggleObservationNumbers),
    ...rowNavigation(editor.originalIndex, editor.rows.length, selectAt, canStep),
    shortcut('back', () => {
      if (editor.dirty) editor.cancel();
      else if (raw && editor.selected) editor.select(null, 'table');
      else onClose();
    }, !editor.pending),
  ], { scope: 'observations' });
  const editable = !raw && !disabled && !!editor.selected;
  const remove = (id: string) => { editor.remove(id); focusTable(); };
  const removeSelected = () => { if (editor.selected) remove(editor.selected); };
  useHotkeys([
    shortcut('remove', removeSelected, editable),
    shortcut('commit', () => { editor.commit(); focusTable(); }, editable && editor.dirty),
  ], { target: tableRef, scope: 'observations' });

  if (!current) return (
    <section data-shortcut-context="observations" className="grid h-full place-items-center">
      <Empty><EmptyDescription>{error || '加载观测记录…'}</EmptyDescription>
        <Button variant="outline" size="sm" onClick={onClose}>返回{backLabel}</Button>
        {error && <Button variant="outline" size="sm" onClick={() => void detailQuery.refetch()}>重试</Button>}
        {raw && error && <Button variant="outline" size="sm"
          onClick={() => useObservationStore.setState({ raw: false, selectedId: null })}>有效观测点</Button>}
      </Empty>
    </section>
  );

  const switchView = () => {
    const selected = editor.rows[editor.originalIndex];
    // Raw rows are in ts/id order, so the first active member is the effective row.
    const representative = raw && selected
      ? editor.rows.find(row => !row.deleted && observationGroupKey(row) === observationGroupKey(selected))
      : selected;
    useObservationStore.setState({
      raw: !raw, targetIndex: null, focusRequest: null,
      selectedId: representative ? String(representative.observation_id) : null,
    });
  };
  const commit = () => { editor.commit(); focusTable(); };
  const cancel = () => { editor.cancel(); focusTable(); };
  const target = !raw && editor.selected && editor.originalIndex >= 0 && (
    <ObservationMoveTarget key={editor.selected} inputRef={targetRef}
      originalIndex={editor.originalIndex} targetIndex={editor.targetIndex}
      count={editor.rows.length} disabled={disabled} onPreview={editor.moveTo}
      onCommit={commit} onCancel={cancel} />
  );
  const diagnostics = current.match.diagnostics;
  const fallback = diagnostics && diagnostics.phase1_result !== 'accepted' && diagnostics.phase1_result !== 'label_conflict'
    ? MATCH_FALLBACK_LABELS[diagnostics.phase1_result] : null;
  const date = observationDate(editor.rows);
  const columns = current.observation_columns.filter(column => column !== 'deleted');
  const columnKinds = columns.map(column => observationColumnKind(column, editor.rows));

  return (
    <section data-shortcut-context="observations" className="main-view observations-view absolute inset-0 flex h-full w-full min-h-0 min-w-0 flex-col overflow-hidden bg-background">
      <DetailViewHeader parent={backLabel} title="观测记录" onBack={onClose} disabled={editor.pending}>
        <strong className="truncate font-mono text-sm font-semibold text-foreground" title={flightKey}>
          {formatFlightLabel(current.summary)}
        </strong>
        {diagnostics?.stage && <StatusBadge dot={false}>{MATCH_STAGE_LABELS[diagnostics.stage]}</StatusBadge>}
        {date && <time dateTime={date} className="tabular-nums">{date}</time>}
        <SurfaceDetailsButton flightKey={flightKey} label={formatFlightLabel(current.summary)}
          movement={current.summary.movement_type} status={current.match.status} disabled={editor.dirty || editor.pending} />
      </DetailViewHeader>

      <FilterBar className="@container">
        {diagnostics && (fallback || diagnostics.conflicts.length > 0) && (
          <FilterRow className="text-xs text-muted-foreground">
            {fallback && <span>{fallback}</span>}
            {diagnostics.conflicts.map(field => (
              <span key={field} className="inline-flex max-w-full flex-wrap items-center gap-2">
                <StatusBadge dot={false} tone="warning">{MATCH_CONFLICT_LABELS[field]}</StatusBadge>
                <span>轨迹 {field === 'stand' ? diagnostics.decoded_od?.stand : diagnostics.decoded_od?.runways.join('/') || '—'}</span>
                <span>上报 {field === 'stand' ? diagnostics.reported_stand : diagnostics.reported_runway}</span>
              </span>
            ))}
          </FilterRow>
        )}
        <FilterRow className="justify-between">
          <SegmentedFilter role="group" aria-label="观测范围">
            <SegmentedFilterItem pressed={!raw} aria-pressed={!raw} disabled={disabled || editor.dirty}
              onClick={() => { if (raw) switchView(); }}>有效观测点</SegmentedFilterItem>
            <SegmentedFilterItem pressed={raw} aria-pressed={raw} disabled={disabled || editor.dirty}
              onClick={() => { if (!raw) switchView(); }}>全部观测点</SegmentedFilterItem>
          </SegmentedFilter>
          {anchor && target ? createPortal(
            <FloatingToolbar className="@container static w-56 justify-center" data-shortcut-context="observations">
              {target}
              <IconActionButton inline label={shortcutHint('commit', '保存')} disabled={disabled || !editor.dirty} onClick={commit}>
                <Check />
              </IconActionButton>
              <IconActionButton inline label={shortcutHint('back', '取消')} disabled={editor.pending} onClick={cancel}>
                <X />
              </IconActionButton>
              <ToolbarSeparator />
              <IconActionButton inline tone="danger" label="删除" disabled={disabled || editor.dirty} onClick={removeSelected}>
                <Trash />
              </IconActionButton>
            </FloatingToolbar>, anchor,
          ) : target}
        </FilterRow>
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
            {editor.refreshFailed && <Button variant="outline" size="sm" disabled={disabled} onClick={editor.retryRefresh}>刷新</Button>}
          </Alert>
        )}
      </FilterBar>

      <DataTableContainer loading={loading || editor.pending} className="observations-content scroll-pt-(--table-header-height)">
        <div ref={tableRef} tabIndex={0} role="region" aria-label="观测记录" className="min-h-full outline-none">

        <Table actionSlots={raw ? 0 : 1} className="min-w-[680px]" data-clock-only={!!date || undefined}>
          <TableHeader>
            <TableRow>
              {columns.map((column, columnIndex) => (
                <TableHead
                  key={column}
                  kind={columnKinds[columnIndex]}
                  sticky={columnIndex === 0 ? 'start' : undefined}
                >
                  {COLUMN_LABELS[column.toLowerCase()] ?? column}
                </TableHead>
              ))}
              {!raw && <TableActionHead>操作</TableActionHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {editor.rows.map((row, index) => (
              <TableRow key={String(row.observation_id)} className="group workbench-state-item"
                data-deleted={row.deleted === true || undefined}
                data-observation-id={String(row.observation_id)}
                data-current={editor.selected === row.observation_id}
                onClick={() => editor.select(String(row.observation_id), 'table')}>

                {columns.map((column, columnIndex) => (
                  <TableCell
                    key={column}
                    kind={columnKinds[columnIndex]}
                    sticky={columnIndex === 0 ? 'start' : undefined}
                    className={columnIndex === 0 ? 'workbench-state-leading' : undefined}
                  >
                    {columnIndex === 0 && row.deleted === true && <span className="sr-only">已删除</span>}
                    {formatObservationCell(column, column === 'record_index' ? index + 1 : row[column], date)}
                    {columnIndex === 0 && editor.dirty && editor.selected === row.observation_id && <StatusBadge dot={false} tone="warning" className="ml-2">待保存</StatusBadge>}
                  </TableCell>
                ))}
                {!raw && <TableActionCell>
                  <TableActions onClick={event => event.stopPropagation()}>
                    <IconActionButton inline reveal={editor.selected === row.observation_id ? undefined : 'table'} tone="danger" label={shortcutHint('remove', '删除')} disabled={disabled}
                      onClick={() => remove(String(row.observation_id))}>
                      <Trash className="h-3.5 w-3.5" />
                    </IconActionButton>
                  </TableActions>
                </TableActionCell>}
              </TableRow>
            ))}
          </TableBody>
        </Table>
        </div>
      </DataTableContainer>

      <PaginationFooter>
        <span className="text-xs text-muted-foreground tabular-nums">共 {current.observation_total} 条</span>
        {editor.dirty && <div className="flex items-center gap-2">
          <Button size="sm" disabled={disabled} onClick={editor.commit}>{shortcutHint('commit', '保存')}</Button>
          <Button variant="outline" size="sm" disabled={editor.pending} onClick={editor.cancel}>{shortcutHint('back', '取消')}</Button>
        </div>}
      </PaginationFooter>
    </section>
  );
}
