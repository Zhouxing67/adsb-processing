import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Crosshair, FileText, MapPinOff, MapPinPlus, RotateCw } from 'lucide-react';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, api } from '@/api/client';
import type { FlightCatalogue, FlightItem, MatchStatus } from '@/api/types';
import { useWorkbench } from '@/app/WorkbenchContext';
import { useMapLayerStore } from '@/app/useMapLayerStore';
import { useMatchSelectionStore } from '@/app/useMatchSelectionStore';
import type { MapFlightInput } from '@/app/WorkbenchContext';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import {
  DataTableContainer,
  IconActionButton,
  PaginationFooter,
  SortableTableHead,
  TablePagination,
  ViewHeader,
  cycleTableSort,
} from '@/components/ui/workbench-shell';
import type { TableSortState } from '@/components/ui/workbench-shell';
import { MATCH_STATUS_LABELS as statusLabels, MOVEMENT_LABELS as movementLabels } from '@/domain/palette';
import { MapBatchConfirmDialog } from '@/features/map/MapBatchConfirmDialog';
import { useMapBatchLoader } from '@/features/map/useMapBatchLoader';
import { routeQueryKeys } from '@/features/routes/routeQueries';
import { copyToClipboard } from '@/lib/clipboard';
import { cn } from '@/lib/utils';
import { FlightBulkBar } from './FlightBulkBar';
import { FlightConfirmDialog } from './FlightConfirmDialog';
import type { ConfirmDialogState } from './FlightConfirmDialog';
import { FlightFilterBar } from './FlightFilterBar';
import type { DraftFilters } from './FlightFilterBar';
import {
  buildFlightFilterChips,
  buildFlightQueryParams as paramsFor,
  countAdvancedFlightFilters,
  toFlightDraft as toDraft,
  validateFlightDraft,
} from './flightFilterHelpers';
import { StandEditorCell } from './StandEditorCell';
import { flightQueryKeys } from './flightQueries';
import { defaultFlightFilters, patchStoredFlightState, readStoredFlightState } from './storage';
import type { FlightFilters, FlightSortColumn } from './storage';

function statusBadgeVariant(status: string) {
  if (status === 'success') return 'success' as const;
  if (status === 'failed') return 'destructive' as const;
  if (status === 'matching' || status === 'queued') return 'warning' as const;
  return 'secondary' as const;
}

interface FlightPanelProps {
  tracking: boolean;
  progress: MatchStatus['progress'] | null;
  submitMatches(keys: string[], force: boolean): Promise<void>;
  onOpenDetail(flightKey: string, onError?: (message: string) => void): Promise<void>;
  active?: boolean;
  splitView?: boolean;
  activeDetailKey?: string | null;
}

interface FlightRowProps {
  item: FlightItem;
  checked: boolean;
  onMap: boolean;
  isIssue: boolean;
  isInspecting: boolean;
  standOptions: string[];
  onToggleMatch(key: string, checked: boolean): void;
  onSaveStand(flightKey: string, standValue: string | null): Promise<void>;
  onOpenDetail(flightKey: string): void;
  onToggleMap(item: FlightItem): void;
  onFocusFlight(flightKey: string): void;
  onRetryMatch(flightKey: string): void;
  onCopyFlightId(flightId: string): void;
}

const FlightRow = memo(function FlightRow({
  item,
  checked,
  onMap,
  isIssue,
  isInspecting,
  standOptions,
  onToggleMatch,
  onSaveStand,
  onOpenDetail,
  onToggleMap,
  onFocusFlight,
  onRetryMatch,
  onCopyFlightId,
}: FlightRowProps) {
  return (
    <TableRow
      data-state={onMap ? 'selected' : undefined}
      className={cn('group', isInspecting && 'bg-primary/5 shadow-[inset_3px_0_0_0_var(--primary)]')}
    >
      <TableCell>
        <Checkbox
          aria-label={`选择航班 ${item.flight_id}`}
          checked={checked}
          onCheckedChange={next => onToggleMatch(item.flight_key, next === true)}
        />
      </TableCell>
      <TableCell>
        <div className="flex items-center gap-1.5">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="xs"
                className="h-auto px-0 py-0 font-medium text-foreground hover:bg-transparent hover:text-primary"
                onClick={() => onCopyFlightId(item.flight_id)}
              >
                {item.flight_number || item.flight_id}
              </Button>
            </TooltipTrigger>
            <TooltipContent side="right" className="font-mono text-[11px]">
              点击复制 {item.flight_id}
            </TooltipContent>
          </Tooltip>
          {isIssue && (
            <Badge
              variant="destructive"
              className="h-4 px-1.5 text-[11px]"
              title={item.issue_reason || '已归档到 match_issues'}
            >
              异常
            </Badge>
          )}
        </div>
      </TableCell>
      <TableCell className="text-foreground">{movementLabels[item.movement_type] ?? '未知'}</TableCell>
      <TableCell>
        <StandEditorCell item={item} standOptions={standOptions} onSave={onSaveStand} />
      </TableCell>
      <TableCell>
        <Badge variant={statusBadgeVariant(item.match.status)}>
          {statusLabels[item.match.status] || item.match.status}
        </Badge>
        {item.match.error && (
          <small className="ml-1.5 text-[11px] text-destructive" title={item.match.error}>
            {item.match.failure_type}
          </small>
        )}
      </TableCell>
      <TableCell className="tabular-nums text-foreground">{item.point_count}</TableCell>
      <TableCell className="tabular-nums text-muted-foreground">
        {item.start_time.replace('T', ' ').slice(0, 19)}
      </TableCell>
      <TableCell>
        <div className="flex items-center gap-0.5">
          <IconActionButton
            reveal="table"
            label="详情"
            tooltip="查看观测记录"
            onClick={() => onOpenDetail(item.flight_key)}
          >
            <FileText className="h-3.5 w-3.5" />
          </IconActionButton>
          <IconActionButton
            variant={onMap ? 'secondary' : 'ghost'}
            reveal={!onMap ? 'table' : undefined}
            label={onMap ? '移出地图' : '加入地图'}
            onClick={() => onToggleMap(item)}
          >
            {onMap ? <MapPinOff className="h-3.5 w-3.5" /> : <MapPinPlus className="h-3.5 w-3.5" />}
          </IconActionButton>
          {onMap && (
            <IconActionButton
              reveal="table"
              className="flight-locate-action"
              label="定位"
              tooltip="在地图中定位"
              onClick={() => onFocusFlight(item.flight_key)}
            >
              <Crosshair className="h-3.5 w-3.5" />
            </IconActionButton>
          )}
          {item.match.status === 'failed' && (
            <IconActionButton
              className="text-destructive hover:text-destructive"
              label="重试"
              tooltip="重新匹配"
              onClick={() => onRetryMatch(item.flight_key)}
            >
              <RotateCw className="h-3.5 w-3.5" />
            </IconActionButton>
          )}
        </div>
      </TableCell>
    </TableRow>
  );
});

export const FlightPanel = memo(function FlightPanel({
  tracking,
  progress,
  submitMatches,
  onOpenDetail,
  active = true,
  splitView = false,
  activeDetailKey = null,
}: FlightPanelProps) {
  const wb = useWorkbench();
  const mapFlights = useMapLayerStore(store => store.flightsLayer.entries);
  const matchSelection = useMatchSelectionStore(store => store.matchSelection);
  const queryClient = useQueryClient();
  const dispatch = wb.dispatch;
  const saved = useMemo(readStoredFlightState, []);
  const initialFilters = useMemo(
    () => ({ ...defaultFlightFilters, ...saved.filters, stands: saved.filters?.stands ?? [] }),
    [saved],
  );
  const [draft, setDraft] = useState<DraftFilters>(() => toDraft(initialFilters));
  const [filters, setFilters] = useState<FlightFilters>(initialFilters);
  const [page, setPage] = useState(Number.isInteger(saved.page) && saved.page! > 0 ? saved.page! : 1);
  const [pageSize, setPageSize] = useState(
    Number.isInteger(saved.pageSize) && saved.pageSize! > 0 ? saved.pageSize! : 20,
  );
  const [sort, setSort] = useState<TableSortState<FlightSortColumn>>(() => ({
    sortBy: saved.sortBy === 'point_count' || saved.sortBy === 'start_time' ? saved.sortBy : null,
    sortDir: saved.sortDir === 'asc' ? 'asc' : 'desc',
  }));
  const [error, setError] = useState('');
  const [allResultsIntent, setAllResultsIntent] = useState<boolean | null>(null);
  const [filteredKeys, setFilteredKeys] = useState<{ catalogue: FlightCatalogue; keys: string[] } | null>(null);
  const [confirmDialog, setConfirmDialog] = useState<ConfirmDialogState>(null);
  const [mutatingIssues, setMutatingIssues] = useState(false);

  const mounted = useRef(true);
  const toggleFilteredSeqRef = useRef(0);
  const standClusters = useMemo(() => wb.state?.stand_clusters ?? [], [wb.state?.stand_clusters]);
  const queryParams = useMemo(
    () => paramsFor(filters, standClusters, page, pageSize, sort),
    [filters, standClusters, page, pageSize, sort],
  );
  const catalogueQuery = useQuery({
    queryKey: flightQueryKeys.catalogue(queryParams),
    queryFn: ({ signal }) => api.catalogue(queryParams, signal),
    enabled: active,
    placeholderData: keepPreviousData,
  });
  const catalogue = catalogueQuery.data ?? null;
  const loading = catalogueQuery.isFetching;
  const pageError = catalogueQuery.error instanceof ApiError && catalogueQuery.error.detail?.context?.total_pages !== undefined;
  const catalogueError = catalogueQuery.error && !pageError
    ? catalogueQuery.error instanceof Error ? catalogueQuery.error.message : '航班目录加载失败'
    : '';
  const invalidateCatalogues = useCallback(
    async () => {
      await queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() });
    },
    [queryClient],
  );

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    const value = catalogueQuery.data;
    if (!value || catalogueQuery.isPlaceholderData) return;
    setDraft(current => {
      const nextMaximum = current.maximum === '' ? String(value.dataset_max_points) : current.maximum;
      const nextStart = !current.start && !current.end && value.dataset_min_date ? value.dataset_min_date : current.start;
      const nextEnd = !current.start && !current.end && value.dataset_max_date ? value.dataset_max_date : current.end;
      if (nextMaximum === current.maximum && nextStart === current.start && nextEnd === current.end) return current;
      return { ...current, maximum: nextMaximum, start: nextStart, end: nextEnd };
    });
  }, [catalogueQuery.data, catalogueQuery.isPlaceholderData]);

  useEffect(() => {
    if (!pageError || !(catalogueQuery.error instanceof ApiError)) return;
    setPage(Math.max(1, Number(catalogueQuery.error.detail?.context?.total_pages)));
  }, [catalogueQuery.error, pageError]);

  useEffect(() => setError(''), [queryParams]);

  useEffect(() => {
    toggleFilteredSeqRef.current += 1;
    setAllResultsIntent(null);
  }, [filters]);

  useEffect(() => {
    patchStoredFlightState({ filters, page, pageSize, sortBy: sort.sortBy, sortDir: sort.sortDir });
  }, [filters, page, pageSize, sort]);

  const toggleSort = useCallback((column: FlightSortColumn) => {
    setSort(current => cycleTableSort(current, column));
    setPage(1);
  }, []);

  const mutateIssues = async (mode: 'add' | 'remove') => {
    const keys = [...matchSelection];
    if (!keys.length) return;
    setMutatingIssues(true);
    try {
      const res = mode === 'add' ? await api.addMatchIssues(keys) : await api.removeMatchIssues(keys);
      dispatch({ type: 'set-issue-keys', keys: res.issue_flight_keys });
      dispatch({
        type: 'status',
        value:
          mode === 'add'
            ? `异常归档完成：新增 ${res.inserted} 条，已存在 ${res.existing} 条`
            : `已从异常归档移出 ${res.deleted} 条航班`,
      });
      await invalidateCatalogues();
      await queryClient.invalidateQueries({ queryKey: routeQueryKeys.all });
    } catch (failure) {
      dispatch({
        type: 'error',
        value: failure instanceof Error ? failure.message : mode === 'add' ? '加入异常归档失败' : '移出异常归档失败',
      });
    } finally {
      setMutatingIssues(false);
    }
  };

  const validateAndApply = () => {
    const result = validateFlightDraft(draft, catalogue);
    if (result.error || !result.filters) {
      setError(result.error ?? '筛选条件无效');
      return false;
    }
    setError('');
    setFilters(result.filters);
    setPage(1);
    return true;
  };

  const resetFilters = () => {
    const value = { ...defaultFlightFilters, maximum: catalogue?.dataset_max_points ?? null };
    setDraft({
      ...toDraft(value),
      start: catalogue?.dataset_min_date ?? '',
      end: catalogue?.dataset_max_date ?? '',
    });
    setFilters(value);
    setPage(1);
    setError('');
  };

  const applyFilterPatch = useCallback(
    (patch: Partial<FlightFilters>) => {
      setFilters(current => {
        const next = { ...current, ...patch };
        const nextDraft = toDraft(next);
        if (!nextDraft.start && !nextDraft.end && catalogue?.dataset_min_date && catalogue?.dataset_max_date) {
          nextDraft.start = catalogue.dataset_min_date;
          nextDraft.end = catalogue.dataset_max_date;
        }
        setDraft(nextDraft);
        return next;
      });
      setPage(1);
      setError('');
    },
    [catalogue?.dataset_min_date, catalogue?.dataset_max_date],
  );

  const toggleMap = useCallback(async (item: FlightItem) => {
    if (useMapLayerStore.getState().flightsLayer.entries.has(item.flight_key)) {
      dispatch({ type: 'map-flight', key: item.flight_key, value: null });
      return;
    }
    try {
      const geometry = await api.geometry(item.flight_key);
      if (!mounted.current) return;
      dispatch({
        type: 'map-flight',
        key: item.flight_key,
        value: {
          geometry,
          label: item.flight_id || geometry.flight_id,
          trajectoryVisible: true,
          pathVisible: true,
        },
      });
    } catch (failure) {
      if (mounted.current) setError(failure instanceof Error ? failure.message : '轨迹加载失败');
    }
  }, [dispatch]);

  const mapLoader = useMapBatchLoader<{ flight_key: string; label?: string }, MapFlightInput>({
    kind: 'flights',
    unitLabel: '航班',
    page,
    totalPages: catalogue?.total_pages ?? 0,
    getKey: item => item.flight_key,
    fetchEntry: async (item, signal) => {
      const geometry = await api.geometry(item.flight_key, signal);
      return {
        geometry,
        label: item.label || geometry.flight_id,
        trajectoryVisible: true,
        pathVisible: true,
      };
    },
    onCommitAdd: entries => dispatch({ type: 'map-flights-batch', entries }),
    onCommitReplace: entries =>
      dispatch({
        type: 'replace-map-flights-batch',
        entries,
        isolateFirst: true,
        preserveView: splitView,
      }),
    fetchPage: async targetPage => {
      const targetParams = paramsFor(filters, standClusters, targetPage, pageSize, sort);
      const nextCatalogue = await queryClient.fetchQuery({
        queryKey: flightQueryKeys.catalogue(targetParams),
        queryFn: ({ signal }) => api.catalogue(targetParams, signal),
      });
      if (mounted.current) {
        setPage(nextCatalogue.page || targetPage);
      }
      return {
        items: nextCatalogue.items.map(item => ({ flight_key: item.flight_key, label: item.flight_id })),
        page: nextCatalogue.page || targetPage,
      };
    },
    onError: setError,
  });

  const addSelectedToMap = () => {
    const pending = [...matchSelection]
      .filter(key => !mapFlights.has(key))
      .map(flight_key => ({ flight_key }));
    if (!pending.length) {
      if (matchSelection.size > 0) {
        dispatch({ type: 'fit-map-flights', preserveView: splitView });
        dispatch({ type: 'status', value: `所选 ${matchSelection.size} 条航班均已在地图中` });
      }
      return;
    }
    mapLoader.addItems(pending);
  };

  const saveStand = useCallback(async (flightKey: string, standValue: string | null) => {
    try {
      await api.updateStand(flightKey, standValue);
      await invalidateCatalogues();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '机位保存失败');
    }
  }, [invalidateCatalogues]);

  const toggleFiltered = async (checked: boolean) => {
    const seq = ++toggleFilteredSeqRef.current;
    try {
      const result = await api.filteredFlights(paramsFor(filters, standClusters));
      if (seq !== toggleFilteredSeqRef.current) return;
      if (catalogue) setFilteredKeys({ catalogue, keys: result.flight_keys });
      dispatch({
        type: checked ? 'merge-match-selection' : 'remove-match-selection',
        keys: result.flight_keys,
      });
      dispatch({
        type: 'status',
        value: checked ? `已选择当前筛选的 ${result.count} 条航班` : `已取消当前筛选的 ${result.count} 条航班`,
      });
    } catch (failure) {
      if (seq === toggleFilteredSeqRef.current) setError(failure instanceof Error ? failure.message : '选择失败');
    } finally {
      if (seq === toggleFilteredSeqRef.current) setAllResultsIntent(null);
    }
  };

  const requestSubmit = useCallback((keys = [...useMatchSelectionStore.getState().matchSelection], force = false) => {
    if (!keys.length) return;
    setConfirmDialog({ kind: 'match', keys, force });
  }, []);

  const handleToggleMatch = useCallback((key: string, checked: boolean) => {
    dispatch({ type: 'toggle-match', key, checked });
  }, [dispatch]);

  const handleOpenDetailRow = useCallback((flightKey: string) => {
    void onOpenDetail(flightKey, setError);
  }, [onOpenDetail]);

  const handleToggleMapRow = useCallback((item: FlightItem) => {
    void toggleMap(item);
  }, [toggleMap]);

  const handleFocusFlightRow = useCallback((flightKey: string) => {
    dispatch({ type: 'focus-flight', key: flightKey, preserveView: splitView });
  }, [dispatch, splitView]);

  const handleRetryMatchRow = useCallback((flightKey: string) => {
    requestSubmit([flightKey], true);
  }, [requestSubmit]);

  const handleCopyFlightId = useCallback((flightId: string) => {
    void copyToClipboard(flightId).then(
      () => dispatch({ type: 'status', value: `已复制航班 ID：${flightId}` }),
      () => dispatch({ type: 'error', value: '复制到剪贴板失败' }),
    );
  }, [dispatch]);

  const executeConfirm = async () => {
    const dialog = confirmDialog;
    setConfirmDialog(null);
    if (!dialog || dialog.kind !== 'match') return;
    try {
      await submitMatches(dialog.keys, dialog.force);
      await invalidateCatalogues();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '任务提交失败');
    }
  };

  const allPageSelected = useMemo(
    () => Boolean(catalogue?.items.length) && catalogue!.items.every(item => matchSelection.has(item.flight_key)),
    [catalogue, matchSelection],
  );

  const needsFilteredKeys = Boolean(
    catalogue && catalogue.total > catalogue.items.length && allPageSelected && matchSelection.size >= catalogue.total,
  );
  useEffect(() => {
    if (!needsFilteredKeys || !catalogue || filteredKeys?.catalogue === catalogue) return;
    let live = true;
    api
      .filteredFlights(paramsFor(filters, standClusters))
      .then(result => {
        if (live) setFilteredKeys({ catalogue, keys: result.flight_keys });
      })
      .catch(failure => {
        if (live) setError(failure instanceof Error ? failure.message : '无法读取筛选结果');
      });
    return () => {
      live = false;
    };
  }, [needsFilteredKeys, filters, standClusters, catalogue, filteredKeys]);

  const allResultsSelected =
    allPageSelected &&
    (catalogue?.total === catalogue?.items.length ||
      (needsFilteredKeys &&
        filteredKeys?.catalogue === catalogue &&
        filteredKeys.keys.every(key => matchSelection.has(key))));

  const datasetMax = catalogue?.dataset_max_points ?? null;
  const advancedActiveCount = useMemo(
    () => countAdvancedFlightFilters(filters, datasetMax),
    [filters, datasetMax],
  );
  const activeChips = useMemo(
    () => buildFlightFilterChips(filters, datasetMax, standClusters, applyFilterPatch),
    [filters, datasetMax, standClusters, applyFilterPatch],
  );

  return (
    <section
      id="flight-sheet"
      className={cn(
        'main-view flight-sheet absolute inset-0 flex h-full w-full min-h-0 min-w-0 flex-col overflow-hidden bg-background',
        !active && 'hidden',
      )}
    >
      <ViewHeader>
        <h2 className="m-0 text-[15px] font-semibold text-foreground">航班</h2>
      </ViewHeader>

      <FlightFilterBar
        draft={draft}
        catalogue={catalogue}
        standClusters={standClusters}
        issueCount={wb.issuesLoaded ? wb.issueKeys.size : (catalogue?.issue_count ?? 0)}
        advancedActiveCount={advancedActiveCount}
        activeChips={activeChips}
        error={error || catalogueError}
        onDraftChange={setDraft}
        onValidateAndApply={validateAndApply}
        onReset={resetFilters}
      />

      <FlightBulkBar
        selectedCount={matchSelection.size}
        pageCount={catalogue?.items.length ?? 0}
        allPageSelected={allPageSelected}
        allResultsChecked={allResultsIntent ?? allResultsSelected}
        canEditIssues={Boolean(catalogue?.can_edit_issues)}
        mutatingIssues={mutatingIssues}
        addingProgress={mapLoader.addingProgress}
        tracking={tracking}
        progress={progress}
        onTogglePage={() => {
          const keys = (catalogue?.items ?? []).map(item => item.flight_key);
          if (!keys.length) return;
          dispatch({
            type: allPageSelected ? 'remove-match-selection' : 'merge-match-selection',
            keys,
          });
        }}
        onToggleAllResults={next => {
          setAllResultsIntent(next);
          void toggleFiltered(next);
        }}
        onClearSelection={() => dispatch({ type: 'set-match-selection', keys: [] })}
        onArchiveIssues={() => void mutateIssues('add')}
        onRemoveIssues={() => void mutateIssues('remove')}
        onAddSelectedToMap={addSelectedToMap}
        onReplacePageToMap={() =>
          void mapLoader.replaceItems(
            (catalogue?.items ?? []).map(item => ({ flight_key: item.flight_key, label: item.flight_id })),
            catalogue?.page || page,
          )
        }
        onCancelAddToMap={mapLoader.cancel}
        onRequestSubmit={() => requestSubmit()}
      />

      <DataTableContainer loading={loading}>
        <Table className="min-w-[740px]">
          <TableHeader>
            <TableRow className="bg-muted hover:bg-muted">
              <TableHead>选择</TableHead>
              <TableHead>航班</TableHead>
              <TableHead>进出港</TableHead>
              <TableHead>机位</TableHead>
              <TableHead>状态</TableHead>
              <SortableTableHead
                label="观测点"
                active={sort.sortBy === 'point_count'}
                direction={sort.sortDir}
                disabled={loading}
                onToggle={() => toggleSort('point_count')}
              />
              <SortableTableHead
                label="开始时间"
                active={sort.sortBy === 'start_time'}
                direction={sort.sortDir}
                disabled={loading}
                onToggle={() => toggleSort('start_time')}
              />
              <TableHead>操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {catalogue?.items.map(item => (
              <FlightRow
                key={item.flight_key}
                item={item}
                checked={matchSelection.has(item.flight_key)}
                onMap={mapFlights.has(item.flight_key)}
                isIssue={wb.issuesLoaded ? wb.issueKeys.has(item.flight_key) : Boolean(item.is_issue)}
                isInspecting={activeDetailKey === item.flight_key}
                standOptions={catalogue.stand_options}
                onToggleMatch={handleToggleMatch}
                onSaveStand={saveStand}
                onOpenDetail={handleOpenDetailRow}
                onToggleMap={handleToggleMapRow}
                onFocusFlight={handleFocusFlightRow}
                onRetryMatch={handleRetryMatchRow}
                onCopyFlightId={handleCopyFlightId}
              />
            ))}
          </TableBody>
        </Table>
      </DataTableContainer>

      <PaginationFooter>
        <TablePagination
          page={catalogue?.page || 0}
          totalPages={catalogue?.total_pages ?? 0}
          totalItems={catalogue?.total ?? 0}
          itemLabel="条"
          pageSize={pageSize}
          disabled={loading}
          onPageChange={setPage}
          onPageSizeChange={nextSize => {
            setPageSize(nextSize);
            setPage(1);
          }}
        />
      </PaginationFooter>

      <FlightConfirmDialog
        dialog={confirmDialog}
        onClose={() => setConfirmDialog(null)}
        onConfirm={() => void executeConfirm()}
      />
      <MapBatchConfirmDialog dialog={mapLoader.confirmDialog} onClose={mapLoader.dismissConfirm} />
    </section>
  );
});
