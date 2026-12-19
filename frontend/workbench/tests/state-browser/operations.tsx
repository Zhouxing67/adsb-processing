import { ODBulk } from '@/features/flights/ODBackfill';
import { RouteBulkBar } from '@/features/routes/RouteBulkBar';
import { BatchStandPopover } from '@/features/flights/BatchStandPopover';
import { useState } from 'react';
import { api } from '@/api/client';
import { flightQueryKeys } from '@/api/flightQueries';
import { useFilteredSelection } from '@/features/shared/useFilteredSelection';
import { useRouteBatchSelection } from '@/features/routes/useRouteBatchSelection';
import { MapBatchConfirmDialog } from '@/features/map/MapBatchConfirmDialog';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { showError, useStatusStore } from '@/state/notifications/useStatusStore';

export function OperationsHarness() {
  const [review, setReview] = useState('');
  const [standAttempts, setStandAttempts] = useState(0);
  const [filter, setFilter] = useState('A');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const selection = useFilteredSelection({
    queryKey: flightQueryKeys.filteredSelection({ q: filter }),
    fetchKeys: async signal => {
      const result = await api.filteredFlights({ q: filter }, signal);
      return { keys: result.flight_keys, count: result.count };
    },
    clear: () => setSelected(new Set()),
    selected, unitLabel: '航班',
    merge: keys => setSelected(current => new Set([...current, ...keys])),
    remove: keys => setSelected(current => new Set([...current].filter(key => !keys.includes(key)))),
    onError: showError,
  });
  const batch = useRouteBatchSelection({ items: [], splitView: true, labelFor: item => item.route_id });
  const routes = useMapLayerStore(store => store.routesLayer.entries.size);
  const status = useStatusStore(store => store.status);
  const error = useStatusStore(store => store.error);
  return <>
    <ODBulk selectedCount={2} getSelected={() => ['A', 'B']} />

    <RouteBulkBar selectedCount={2} selectedOnMapCount={0} selectablePageCount={2} totalFilteredCount={2}
      allPageSelected allResultsChecked resultsDisabled={false} addingProgress={null} onTogglePage={() => {}} onToggleAllResults={() => {}}
      onClearSelection={() => {}} onAddSelectedToMap={() => {}} onReplacePageToMap={() => {}}
      onRemoveSelectedFromMap={() => {}} onCancelAddToMap={() => {}} onDetect={() => {}}
      onBatchReview={async (status, note) => { setReview(JSON.stringify({ status, note })); return true; }} />
    <output data-testid="review-patch">{review}</output>
    <BatchStandPopover selectedCount={2} disabled={false} standOptions={['A01']} onBatchSaveStand={async () => {
      setStandAttempts(current => current + 1);
      if (standAttempts === 0) throw new Error('failed');
    }} />
    <output data-testid="stand-attempts">{standAttempts}</output>
    <button onClick={() => setFilter('A')}>filter A</button>
    <button onClick={() => setFilter('B')}>filter B</button>
    <button onClick={() => setFilter('F')}>filter failing</button>
    <button onClick={() => void selection.toggle(true)}>select results</button>
    <button onClick={() => void selection.toggle(false)}>deselect results</button>
    <output data-testid="selection-checked">{String(selection.checked)}</output>
    <output data-testid="selected-keys">{[...selected].sort().join(',')}</output>
    <button onClick={mapActions.clearRoutes}>clear routes</button>
    <output data-testid="route-count">{routes}</output>
    <output data-testid="operation-status">{status}</output>
    <output data-testid="operation-error">{error}</output>
    <button onClick={() => batch.addSelectedToMap(Array.from({ length: 53 }, (_, i) => 'R' + i))}>异常加入地图</button>
    {batch.addingProgress && <button onClick={batch.cancelAddToMap}>取消加载</button>}
    <MapBatchConfirmDialog dialog={batch.confirmDialog} onClose={batch.dismissConfirm} />
  </>;
}
