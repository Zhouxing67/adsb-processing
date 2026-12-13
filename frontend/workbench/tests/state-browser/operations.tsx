import { ODRowActions, ODBulk } from '@/features/flights/ODReview';
import { RouteBulkBar } from '@/features/routes/RouteBulkBar';
import { BatchStandPopover } from '@/features/flights/BatchStandPopover';
import { useState } from 'react';
import { api } from '@/api/client';
import type { RouteAnomalyResult } from '@/api/types';
import { flightQueryKeys } from '@/api/flightQueries';
import { useFilteredSelection } from '@/features/shared/useFilteredSelection';
import { RouteAnomaliesPanel } from '@/features/routes/RouteAnomaliesPanel';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { showError, useStatusStore } from '@/state/notifications/useStatusStore';

const anomalies = {
  checked_count: 53, anomalous_count: 53,
  items: Array.from({ length: 53 }, (_, index) => ({
    route_id: `R${index}`, movement: 'arrival', stand_ref: `A${index}`, runway_ref: '01',
    status: 'candidate', total_length_m: 100, flight_count: 1, reasons: [],
  })),
} as RouteAnomalyResult;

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
  const routes = useMapLayerStore(store => store.routesLayer.entries.size);
  const status = useStatusStore(store => store.status);
  const error = useStatusStore(store => store.error);
  return <>
    <ODRowActions flightKey="A" candidates={[{ field: 'stand', value: '520', state: 'pending', reason: 'unverified', can_accept: true, token: 'single-token' }]} />
    <ODBulk selection={new Set(['A', 'B'])} getSelected={() => ['A', 'B']} />

    <RouteBulkBar selectedCount={2} selectedOnMapCount={0} selectablePageCount={2} totalFilteredCount={2}
      allPageSelected allResultsChecked resultsDisabled={false} addingProgress={null} onTogglePage={() => {}} onToggleAllResults={() => {}}
      onClearSelection={() => {}} onAddSelectedToMap={() => {}} onReplacePageToMap={() => {}}
      onRemoveSelectedFromMap={() => {}} onCancelAddToMap={() => {}} onDetectSelectedAnomalies={() => {}}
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
    <div style={{ height: 600 }}><RouteAnomaliesPanel result={anomalies} splitView onClose={() => {}} /></div>
  </>;
}
