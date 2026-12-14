import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { flightQueryKeys } from '@/api/flightQueries';
import { useFlightPanelController } from '@/features/flights/useFlightPanelController';
import { useRouteLibraryController } from '@/features/routes/useRouteLibraryController';
import { matchSelectionActions } from '@/state/flights/useMatchSelectionStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { mapActions } from '@/state/map/mapActions';
import { useStatusStore } from '@/state/notifications/useStatusStore';

export function RouteSelectionHarness() {
  const c = useRouteLibraryController(true, true);
  const mapCount = useMapLayerStore(store => store.routesLayer.entries.size);
  const error = useStatusStore(store => store.error);
  return <>
    <button onClick={() => c.setDraft(value => ({ ...value, query: 'B' }))}>edit draft</button>
    <button onClick={c.applyFilters}>apply draft</button>
    <button onClick={c.resetFilters}>reset filters</button>
    <button onClick={() => c.applyImmediatePatch({ movement: 'departure' })}>quick filter</button>
    <button onClick={() => c.filterSameOd(c.data!.items[0], 'runway')}>same OD</button>
    <button onClick={c.batch.toggleSelectPage}>select page</button>
    <button onClick={() => c.toggleAllResults(true)}>select all</button>
    <button onClick={() => c.setPage(2)}>page two</button>
    <button onClick={() => c.toggleSort('flight_count')}>sort</button>
    <button onClick={() => c.setPageSize(50)}>page size</button>
    <button onClick={() => c.invalidateRoutes()}>refresh</button>
    <button disabled={c.selectionBlocked} onClick={() => c.applyBatchReview('verified')}>bulk submit</button>
    <button onClick={() => c.applyBatchReview('verified')}>force bulk</button>
    <button onClick={() => mapActions.setRoute({ routeId: 'mapped', value: { label: 'mapped' } })}>seed map</button>
    <output data-testid="filter-query">{c.filters.query}</output>
    <output data-testid="page-size">{c.pageSize}</output>
    <output data-testid="sort-by">{c.sort.sortBy}</output>
    <output data-testid="selection">{[...c.batch.selectedRouteIds].sort().join(',')}</output>
    <output data-testid="blocked">{String(c.selectionBlocked)}</output>
    <output data-testid="loaded">{String(!c.loading && Boolean(c.data))}</output>
    <output data-testid="page">{c.data?.page}</output>
    <output data-testid="map-count">{mapCount}</output>
    <output data-testid="selection-error">{error}</output>
  </>;
}

export function FlightSelectionHarness() {
  const [draft, setDraft] = useState('');
  const client = useQueryClient();
  const [submitted, setSubmitted] = useState<string[]>([]);
  const c = useFlightPanelController({ active: true, splitView: true, onOpenDetail: async () => {},
    submitMatches: async keys => setSubmitted(keys) });
  const mapCount = useMapLayerStore(store => store.flightsLayer.entries.size);
  return <>
    <button onClick={() => setDraft('B')}>edit draft</button>
    <button onClick={() => c.applyFilters({ ...c.filters, query: draft })}>apply draft</button>
    <button onClick={c.resetFilters}>reset filters</button>
    <button onClick={() => c.applyFilters({ ...c.filters, movement: 'departure' })}>quick filter</button>
    <button onClick={() => c.requestSubmit()}>prepare match</button>
    <button onClick={() => c.handleToggleMatch('A1', false)}>deselect A1</button>
    <button onClick={() => void c.executeConfirm()}>confirm match</button>
    <output data-testid="submitted-match">{submitted.join(',')}</output>
    <button onClick={() => matchSelectionActions.mergeSelection(c.catalogue!.items.map(item => item.flight_key))}>select page</button>
    <button onClick={() => c.toggleFiltered(true)}>select all</button>
    <button onClick={() => c.setPage(2)}>page two</button>
    <button onClick={() => c.toggleSort('point_count')}>sort</button>
    <button onClick={() => c.setPageSize(50)}>page size</button>
    <button onClick={() => client.invalidateQueries({ queryKey: flightQueryKeys.catalogues() })}>refresh</button>
    <button disabled={c.selectionBlocked} onClick={() => void c.batchSaveStand('X').catch(() => {})}>bulk submit</button>
    <button onClick={() => void c.batchSaveStand('X').catch(() => {})}>force bulk</button>
    <button onClick={() => mapActions.setFlight({ key: 'mapped', value: { label: 'mapped' } })}>seed map</button>
    <output data-testid="filter-query">{c.filters.query}</output>
    <output data-testid="page-size">{c.pageSize}</output>
    <output data-testid="sort-by">{c.sort.sortBy}</output>
    <output data-testid="selection">{[...c.matchSelection].sort().join(',')}</output>
    <output data-testid="blocked">{String(c.selectionBlocked)}</output>
    <output data-testid="loaded">{String(!c.loading && Boolean(c.catalogue))}</output>
    <output data-testid="page">{c.catalogue?.page}</output>
    <output data-testid="map-count">{mapCount}</output>
    <output data-testid="selection-error">{c.error}</output>
  </>;
}


export function SelectionMemoryHarness({ kind }: { kind: 'flight' | 'route' }) {
  const [visible, setVisible] = useState(true);
  return <>
    <button onClick={() => setVisible(value => !value)}>toggle table</button>
    {visible && (kind === 'flight' ? <FlightSelectionHarness /> : <RouteSelectionHarness />)}
  </>;
}
