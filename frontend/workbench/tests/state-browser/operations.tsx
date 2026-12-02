import { useState } from 'react';
import { api } from '@/api/client';
import type { RouteAnomalyResult } from '@/api/types';
import { flightQueryKeys } from '@/features/flights/flightQueries';
import { useFilteredSelection } from '@/features/shared/useFilteredSelection';
import { RouteAnomaliesPanel } from '@/features/routes/RouteAnomaliesPanel';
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
  const [filter, setFilter] = useState('A');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const selection = useFilteredSelection({
    queryKey: flightQueryKeys.filteredSelection({ q: filter }, 0),
    fetchKeys: async signal => {
      const result = await api.filteredFlights({ q: filter }, signal);
      return { keys: result.flight_keys, count: result.count };
    },
    selected, allPageSelected: selected.has(`${filter}1`), pageCount: 1, total: 2, unitLabel: '航班',
    merge: keys => setSelected(current => new Set([...current, ...keys])),
    remove: keys => setSelected(current => new Set([...current].filter(key => !keys.includes(key)))),
    onError: showError,
  });
  const routes = useMapLayerStore(store => store.routesLayer.entries.size);
  const status = useStatusStore(store => store.status);
  const error = useStatusStore(store => store.error);
  return <>
    <button onClick={() => setFilter('A')}>filter A</button>
    <button onClick={() => setFilter('B')}>filter B</button>
    <button onClick={() => setFilter('F')}>filter failing</button>
    <button onClick={() => void selection.toggle(true)}>select results</button>
    <button onClick={() => void selection.toggle(false)}>deselect results</button>
    <output data-testid="selection-checked">{String(selection.checked)}</output>
    <output data-testid="selected-keys">{[...selected].sort().join(',')}</output>
    <output data-testid="route-count">{routes}</output>
    <output data-testid="operation-status">{status}</output>
    <output data-testid="operation-error">{error}</output>
    <div style={{ height: 600 }}><RouteAnomaliesPanel result={anomalies} splitView onClose={() => {}} /></div>
  </>;
}
