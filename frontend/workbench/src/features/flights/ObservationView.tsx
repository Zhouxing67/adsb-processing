import { flightDetailOptions } from '@/api/flightQueries';
import { useObservationStore } from '@/state/map/useObservationStore';
import { navigateTo } from '@/state/workbench/useNavigationStore';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import { useQuery } from '@tanstack/react-query';
import { ArrowLeft, Trash } from '@phosphor-icons/react';
import { useEffect, useRef } from 'react';

import { Alert, AlertDescription } from '@/components/ui/alert';
import { observationGroupKey } from '@/domain/observations';
import { formatFlightLabel } from '@/domain/features';
import { MATCH_CONFLICT_LABELS, MATCH_FALLBACK_LABELS, MATCH_STAGE_LABELS } from '@/domain/palette';
import { StatusBadge } from '@/components/ui/status-badge';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { TableActionHead, TableActionCell, TableActions, type TableCellKind, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { DataTableContainer, FilterBar, IconActionButton, PaginationFooter, ViewHeader } from '@/components/ui/workbench-shell';

import { useObservationEditor } from './useObservationEditor';
import { ObservationMoveTarget } from './ObservationMoveTarget';
import { isEditableTarget } from '@/components/ui/keyboard-shortcuts-core';

interface ObservationViewProps {
  support?: boolean;
  flightKey: string | null;
  onClose(): void;
}

const COLUMN_LABELS: Record<string, string> = {
  record_index: '序号',
  record_count: '记录数',
  timestamp: '时间',
  longitude: '经度',
  latitude: '纬度',
  altitude: '高度',
  groundspeed: '地速',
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

function formatObservationCell(column: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  const key = column.toLowerCase();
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

export function ObservationView({ flightKey, onClose, support = false }: ObservationViewProps) {
  const shortcutContext = support ? 'support-observations' : 'observations';
  const focusSequence = useObservationStore(store => store.focusSequence);
  const raw = useObservationStore(store => store.raw);
  const targetRef = useRef<HTMLInputElement>(null);
  const handledFocus = useRef(0);
  const tableRef = useRef<HTMLDivElement>(null);
  const detailQuery = useQuery({
    ...flightDetailOptions(flightKey ?? '', raw),
    enabled: Boolean(flightKey),
  });
  const current = detailQuery.data;
  const editor = useObservationEditor(flightKey ?? '', current);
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
    if (!focusSequence || handledFocus.current === focusSequence || disabled) return;
    handledFocus.current = focusSequence;
    if (raw || !targetRef.current) {
      tableRef.current?.focus({ preventScroll: true });
      return;
    }
    targetRef.current.focus({ preventScroll: true });
    targetRef.current.select();
  }, [focusSequence, disabled, raw]);
  const focusTable = () => tableRef.current?.focus({ preventScroll: true });

  const stepPoint = (delta: -1 | 1) => {
    const index = editor.originalIndex < 0 ? (delta > 0 ? 0 : editor.rows.length - 1) : editor.originalIndex + delta;
    const row = editor.rows[index];
    if (row) {
      editor.select(String(row.observation_id));
      focusTable();
    }
  };
  const canStep = !disabled && !editor.dirty;
  useKeyboardShortcuts([
    shortcut('previousPoint', () => stepPoint(-1), canStep),
    shortcut('nextPoint', () => stepPoint(1), canStep),
    shortcut(raw && editor.selected ? 'clearObservation' : 'closeObservations', () => {
      if (editor.dirty) editor.cancel();
      else if (raw && editor.selected) editor.select(null, true);
      else onClose();
    }, !editor.pending),
  ], { contexts: [shortcutContext], scope: 'editor' });

  if (!flightKey) {
    return (
      <section data-shortcut-context={shortcutContext} className="main-view observations-view absolute inset-0 flex h-full w-full items-center justify-center bg-background">
        <Empty>
          <EmptyDescription>请选择航班</EmptyDescription>
        </Empty>
      </section>
    );
  }
  if (!current) return (
    <section data-shortcut-context={shortcutContext} className="grid h-full place-items-center">
      <Empty><EmptyDescription>{error || '加载观测记录…'}</EmptyDescription>
        {support && <Button variant="outline" size="sm" onClick={onClose}>返回支撑航班</Button>}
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
      raw: !raw, targetIndex: null,
      selectedId: representative ? String(representative.observation_id) : null,
    });
  };
  const diagnostics = current.match.diagnostics;
  const columns = current.observation_columns.filter(column => column !== 'deleted');
  const columnKinds = columns.map(column => observationColumnKind(column, editor.rows));

  return (
    <section data-shortcut-context={shortcutContext} className="main-view observations-view absolute inset-0 flex h-full w-full min-h-0 min-w-0 flex-col overflow-hidden bg-background">
      <ViewHeader className="gap-3">
        <Button variant="outline" size="sm" onClick={support ? onClose : () => navigateTo('flights')} disabled={support && editor.pending}>
          <ArrowLeft className="h-3.5 w-3.5" />
          {support ? '支撑航班' : '航班列表'}
        </Button>
        <div className="flex min-w-0 flex-1 items-baseline gap-2">
          <h2 className="m-0 truncate text-[15px] font-semibold text-foreground">
            {raw ? '全部观测点' : '有效观测点'} {formatFlightLabel(current.summary)}
          </h2>
          <span className="text-xs text-muted-foreground tabular-nums">{current.observation_total} 条</span>
          {raw && <StatusBadge dot={false}>只读</StatusBadge>}
        </div>
      </ViewHeader>

      {diagnostics && (
        <div className="flex flex-wrap items-center gap-2 px-3 py-1 text-xs text-muted-foreground">
          {diagnostics.stage && <Badge variant="secondary">{MATCH_STAGE_LABELS[diagnostics.stage]}</Badge>}
          {diagnostics.phase1_result !== 'accepted' && diagnostics.phase1_result !== 'label_conflict' && (
            <span>{MATCH_FALLBACK_LABELS[diagnostics.phase1_result]}</span>
          )}
          {diagnostics.conflicts.map(field => (
            <span key={field} className="inline-flex items-center gap-2">
              <StatusBadge dot={false} tone="warning">{MATCH_CONFLICT_LABELS[field]}</StatusBadge>
              <span>轨迹 {field === 'stand' ? diagnostics.decoded_od?.stand : diagnostics.decoded_od?.runways.join('/') || '—'}
              </span>
              <span>上报 {field === 'stand' ? diagnostics.reported_stand : diagnostics.reported_runway}</span>
            </span>
          ))}
        </div>
      )}

      <FilterBar className="py-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button variant="outline" size="sm" disabled={disabled || editor.dirty} onClick={switchView}>
            {raw ? '有效观测点' : '全部观测点'}
          </Button>
          {!raw && editor.selected && editor.originalIndex >= 0 && <ObservationMoveTarget key={editor.selected} inputRef={targetRef}
            originalIndex={editor.originalIndex} targetIndex={editor.targetIndex}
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
        <div ref={tableRef} tabIndex={0} role="region" data-shortcut-context={shortcutContext} aria-label="观测记录" className="min-h-full outline-none"
          onKeyDown={event => {
            if (raw || isEditableTarget(event.target) || disabled || !editor.selected || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
            if (!['Delete', 'Enter'].includes(event.key)) return;
            event.preventDefault();
            event.stopPropagation();
            if (event.key === 'Delete') editor.remove(editor.selected);
            if (event.key === 'Enter') editor.commit();
            focusTable();
          }}>

        <Table actionSlots={raw ? 0 : 1} className="min-w-[680px]">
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
                onClick={() => editor.select(String(row.observation_id), true)}>

                {columns.map((column, columnIndex) => (
                  <TableCell
                    key={column}
                    kind={columnKinds[columnIndex]}
                    sticky={columnIndex === 0 ? 'start' : undefined}
                    className={columnIndex === 0 ? 'workbench-state-leading' : undefined}
                  >
                    {columnIndex === 0 && row.deleted === true && <span className="sr-only">已删除</span>}
                    {formatObservationCell(column, column === 'record_index' ? index + 1 : row[column])}
                    {columnIndex === 0 && editor.dirty && editor.selected === row.observation_id && <StatusBadge dot={false} tone="warning" className="ml-2">待保存</StatusBadge>}
                  </TableCell>
                ))}
                {!raw && <TableActionCell>
                  <TableActions onClick={event => event.stopPropagation()}>
                    <IconActionButton inline tone="danger" label="删除 (Delete)" disabled={disabled}
                      onClick={() => { editor.remove(String(row.observation_id)); focusTable(); }}>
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
          <Button size="sm" disabled={disabled} onClick={editor.commit}>保存 (Enter)</Button>
          <Button variant="outline" size="sm" disabled={editor.pending} onClick={editor.cancel}>取消 (Esc)</Button>
        </div>}
      </PaginationFooter>
    </section>
  );
}
