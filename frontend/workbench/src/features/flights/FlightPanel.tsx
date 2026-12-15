import { FlightCatalogueSortHead } from './FlightCatalogueCells';
import type { FlightInspection } from './useFlightInspection';
import { Button } from '@/components/ui/button';
import { memo, useEffect, useRef } from 'react';

import { Checkbox } from '@/components/ui/checkbox';
import { TableActionHead, Table, TableBody, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  DataTableContainer,
  PaginationFooter,
  TablePagination,
  ViewHeader,
} from '@/components/ui/workbench-shell';
import { MapBatchConfirmDialog } from '@/features/map/MapBatchConfirmDialog';
import { cn } from '@/lib/utils';
import { matchSelectionActions } from '@/state/flights/useMatchSelectionStore';
import { FlightBulkBar } from './FlightBulkBar';
import { FlightConfirmDialog } from './FlightConfirmDialog';
import { FlightFilterBar } from './FlightFilterBar';

import type { FlightPanelProps } from './flightPanelTypes';
import { FlightRow } from './FlightRow';
import type { useFlightPanelController } from './useFlightPanelController';

export const FlightPanel = memo(function FlightPanel({
  progress, active = true, controller, inspection,
}: FlightPanelProps & { controller: ReturnType<typeof useFlightPanelController>; inspection?: FlightInspection }) {
  const {
    tracking, standClusters, catalogue, displayRows, refreshCatalogue, filters, error, setError, catalogueError,
    advancedActiveCount, activeChips,
    applyFilters, resetFilters, matchSelection, allPageSelected, allResultsChecked,
    mutatingIssues, mapLoader, toggleFiltered,
    mutateIssues, addSelectedToMap, requestSubmit, loading,
    sort, toggleSort, mapFlights, handleToggleMatch, saveStand, batchSaveStand, saveRunway, batchSaveRunway,
    handleOpenDetailRow, handleToggleMapRow, handleFocusFlightRow, handleRetryMatchRow, handleCopyFlightId,
    pageSize, setPage, setPageSize, confirmDialog, setConfirmDialog,
    executeConfirm, selectionBlocked, getSelected,
  } = controller;

  const tableRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!inspection?.currentKey) return;
    const row = Array.from(tableRef.current?.querySelectorAll<HTMLTableRowElement>('tr[data-flight-key]') ?? [])
      .find(row => row.dataset.flightKey === inspection.currentKey);
    row?.scrollIntoView({ block: 'nearest' });
  }, [inspection?.currentKey]);
  const editableStandOptions = catalogue?.graph_stand_options?.length
    ? catalogue.graph_stand_options
    : (catalogue?.stand_options ?? []);
  const editableRunwayOptions = catalogue?.graph_runway_options ?? [];
  const toggleSelectPage = () => {
    const keys = (catalogue?.items ?? []).map(item => item.flight_key);
    if (!keys.length) return;
    (allPageSelected ? matchSelectionActions.removeSelection : matchSelectionActions.mergeSelection)(keys);
  };

  return (
    <section
      ref={tableRef}
      id="flight-sheet" data-shortcut-context="flights"
      className={cn(
        'main-view flight-sheet absolute inset-0 flex h-full w-full min-h-0 min-w-0 flex-col overflow-hidden bg-background',
        !active && 'hidden',
      )}
    >
      <ViewHeader>
        <h2 className="m-0 text-[15px] font-semibold text-foreground">航班</h2>
        {displayRows.some(row => row.retained) && <Button size="xs" variant="ghost" onClick={controller.clearRetained}>清除暂留</Button>}

      </ViewHeader>

      <FlightFilterBar
        filters={filters}
        catalogue={catalogue}
        standClusters={standClusters}
        issueCount={catalogue?.issue_count ?? 0}
        advancedActiveCount={advancedActiveCount}
        activeChips={activeChips}
        error={error || catalogueError}
        onError={setError}
        onApply={applyFilters}
        onReset={resetFilters}
        onRefresh={() => void refreshCatalogue()}
      />

      <FlightBulkBar
        resultsDisabled={controller.resultsDisabled}
        selectionBlocked={selectionBlocked}
        getSelected={getSelected}
        selectedCount={matchSelection.size}
        allPageSelected={allPageSelected}
        allResultsChecked={allResultsChecked}
        mutatingIssues={mutatingIssues}
        standOptions={editableStandOptions}
        runwayOptions={editableRunwayOptions}
        addingProgress={mapLoader.addingProgress}
        tracking={tracking}
        progress={progress}
        onTogglePage={toggleSelectPage}
        onToggleAllResults={next => {
          void toggleFiltered(next);
        }}
        onClearSelection={() => matchSelectionActions.setSelection([])}
        onArchiveIssues={() => void mutateIssues('add')}
        onRemoveIssues={() => void mutateIssues('remove')}
        onBatchSaveStand={batchSaveStand}
        onBatchSaveRunway={batchSaveRunway}
        onAddSelectedToMap={addSelectedToMap}
        onCancelAddToMap={mapLoader.cancel}
        onRequestSubmit={() => requestSubmit()}
      />

      <DataTableContainer loading={loading}>
        <Table actionSlots={5} className="min-w-[800px]">
          <TableHeader>
            <TableRow>
              <TableHead kind="selection">
                <Checkbox
                  aria-label="全选本页航班"
                  disabled={!catalogue?.items.length}
                  checked={Boolean(catalogue?.items.length) && allPageSelected}
                  onCheckedChange={toggleSelectPage}
                />
              </TableHead>
              <FlightCatalogueSortHead
                column="flight_number"
                active={sort.sortBy === 'flight_number'}
                direction={sort.sortDir}
                disabled={loading}
                onToggle={() => toggleSort('flight_number')}
              />
              <TableHead>进出港</TableHead>
              <FlightCatalogueSortHead
                column="stand"
                active={sort.sortBy === 'stand'}
                direction={sort.sortDir}
                disabled={loading}
                onToggle={() => toggleSort('stand')}
              />
              <FlightCatalogueSortHead
                column="runway"
                active={sort.sortBy === 'runway'}
                direction={sort.sortDir}
                disabled={loading}
                onToggle={() => toggleSort('runway')}
              />
              <TableHead>状态</TableHead>
              <FlightCatalogueSortHead
                column="point_count"
                active={sort.sortBy === 'point_count'}
                direction={sort.sortDir}
                disabled={loading}
                onToggle={() => toggleSort('point_count')}
              />
              <FlightCatalogueSortHead
                column="start_time"
                active={sort.sortBy === 'start_time'}
                direction={sort.sortDir}
                disabled={loading}
                onToggle={() => toggleSort('start_time')}
              />
              <TableActionHead>操作</TableActionHead>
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
                isInspecting={Boolean(inspection && inspection.currentKey === item.flight_key)}
                onInspect={inspection ? key => inspection.source === 'table' ? inspection.select(key) : inspection.start(key) : undefined}
                inspectionActive={Boolean(inspection)}
                standOptions={editableStandOptions}
                runwayOptions={editableRunwayOptions}
                onToggleMatch={handleToggleMatch}
                onSaveStand={saveStand}
                onSaveRunway={saveRunway}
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
          itemLabel="架次"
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
