import type { FlightInspection } from './useFlightInspection';
import { Button } from '@/components/ui/button';
import { memo, useEffect, useRef } from 'react';

import { Checkbox } from '@/components/ui/checkbox';
import { Table, TableBody, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  DataTableContainer,
  PaginationFooter,
  SortableTableHead,
  TablePagination,
  ViewHeader,
} from '@/components/ui/workbench-shell';
import { MapBatchConfirmDialog } from '@/features/map/MapBatchConfirmDialog';
import { cn } from '@/lib/utils';
import { matchSelectionActions } from '@/state/flights/useMatchSelectionStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { FlightBulkBar } from './FlightBulkBar';
import { FlightConfirmDialog } from './FlightConfirmDialog';
import { FlightFilterBar } from './FlightFilterBar';

import type { FlightPanelProps } from './flightPanelTypes';
import { ODBulk } from './ODReview';
import { FlightRow } from './FlightRow';
import type { useFlightPanelController } from './useFlightPanelController';

export const FlightPanel = memo(function FlightPanel({
  tracking, progress, active = true, activeDetailKey = null, controller, inspection,
}: FlightPanelProps & { controller: ReturnType<typeof useFlightPanelController>; inspection?: FlightInspection }) {
  const {
    standClusters, catalogue, displayRows, refreshCatalogue, filters, error, setError, catalogueError,
    issueKeys, issuesLoaded, advancedActiveCount, activeChips,
    applyFilters, resetFilters, matchSelection, allPageSelected, allResultsChecked,
    mutatingIssues, mapLoader, toggleFiltered,
    mutateIssues, addSelectedToMap, page, requestSubmit, loading,
    sort, toggleSort, mapFlights, handleToggleMatch, saveStand, batchSaveStand,
    handleOpenDetailRow, handleToggleMapRow, handleFocusFlightRow, handleRetryMatchRow, handleCopyFlightId,
    pageSize, setPage, setPageSize, confirmDialog, setConfirmDialog,
    executeConfirm, selectionBlocked, getSelected,
  } = controller;

  const tableRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!inspection?.active || !inspection.currentKey) return;
    const row = Array.from(tableRef.current?.querySelectorAll<HTMLTableRowElement>('tr[data-flight-key]') ?? [])
      .find(row => row.dataset.flightKey === inspection.currentKey);
    row?.scrollIntoView({ block: 'nearest' });
  }, [inspection?.active, inspection?.currentKey]);
  const isolatedMapFlightKey = useMapLayerStore(store => store.flightsLayer.isolatedKey);
  const editableStandOptions = catalogue?.graph_stand_options?.length
    ? catalogue.graph_stand_options
    : (catalogue?.stand_options ?? []);

  return (
    <section
      ref={tableRef}
      id="flight-sheet"
      className={cn(
        'main-view flight-sheet absolute inset-0 flex h-full w-full min-h-0 min-w-0 flex-col overflow-hidden bg-background',
        !active && 'hidden',
      )}
    >
      <ViewHeader>
        <h2 className="m-0 text-[15px] font-semibold text-foreground">航班</h2>
        {inspection && <Button size="sm" variant={inspection.active ? 'secondary' : 'outline'} onClick={() => inspection.active ? inspection.stop() : inspection.start()}>
          {inspection.active ? '退出巡检' : '巡检航班'}
        </Button>}
      </ViewHeader>

      <FlightFilterBar
        filters={filters}
        catalogue={catalogue}
        standClusters={standClusters}
        issueCount={issuesLoaded ? issueKeys.size : (catalogue?.issue_count ?? 0)}
        advancedActiveCount={advancedActiveCount}
        activeChips={activeChips}
        error={error || catalogueError}
        onError={setError}
        onApply={applyFilters}
        onReset={resetFilters}
        onRefresh={() => void refreshCatalogue()}
      />

      <FlightBulkBar
        reviewActions={<ODBulk selection={matchSelection} disabled={selectionBlocked || tracking} getSelected={getSelected} />}
        selectionBlocked={selectionBlocked}
        getSelected={getSelected}
        selectedCount={matchSelection.size}
        pageCount={catalogue?.items.length ?? 0}
        allPageSelected={allPageSelected}
        allResultsChecked={allResultsChecked}
        mutatingIssues={mutatingIssues}
        standOptions={editableStandOptions}
        addingProgress={mapLoader.addingProgress}
        tracking={tracking}
        progress={progress}
        onTogglePage={() => {
          const keys = (catalogue?.items ?? []).map(item => item.flight_key);
          if (!keys.length) return;
          (allPageSelected ? matchSelectionActions.removeSelection : matchSelectionActions.mergeSelection)(keys);
        }}
        onToggleAllResults={next => {
          void toggleFiltered(next);
        }}
        onClearSelection={() => matchSelectionActions.setSelection([])}
        onArchiveIssues={() => void mutateIssues('add')}
        onRemoveIssues={() => void mutateIssues('remove')}
        onBatchSaveStand={batchSaveStand}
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
        <Table className="min-w-[800px]">
          <TableHeader>
            <TableRow className="bg-muted hover:bg-muted">
              <TableHead className="w-9">
                <Checkbox
                  aria-label="全选本页航班"
                  disabled={!catalogue?.items.length}
                  checked={Boolean(catalogue?.items.length) && allPageSelected}
                  onCheckedChange={() => {
                    const keys = (catalogue?.items ?? []).map(item => item.flight_key);
                    if (!keys.length) return;
                    (allPageSelected ? matchSelectionActions.removeSelection : matchSelectionActions.mergeSelection)(keys);
                  }}
                />
              </TableHead>
              <TableHead>航班</TableHead>
              <TableHead>进出港</TableHead>
              <TableHead>机位</TableHead>
              <TableHead>跑道</TableHead>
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
            {displayRows.map(({ item, retained, retentionLabel }) => (
              <FlightRow
                key={item.flight_key}
                item={item}
                checked={!retained && matchSelection.has(item.flight_key)}
                retained={retained}
                retentionLabel={retentionLabel}
                onMap={mapFlights.has(item.flight_key)}
                isIssue={issuesLoaded ? issueKeys.has(item.flight_key) : Boolean(item.is_issue)}
                isInspecting={inspection?.active ? inspection.currentKey === item.flight_key : activeDetailKey === item.flight_key || isolatedMapFlightKey === item.flight_key}
                onInspect={inspection ? key => inspection.active ? inspection.select(key) : inspection.start(key) : undefined}
                inspectionActive={inspection?.active}
                standOptions={editableStandOptions}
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
        disabled={Boolean(confirmDialog?.selectionBased && selectionBlocked)}
        onClose={() => setConfirmDialog(null)}
        onConfirm={() => void executeConfirm()}
        onForceChange={force => setConfirmDialog(prev => (prev ? { ...prev, force } : prev))}
      />
      <MapBatchConfirmDialog dialog={mapLoader.confirmDialog} onClose={mapLoader.dismissConfirm} />
    </section>
  );
});
