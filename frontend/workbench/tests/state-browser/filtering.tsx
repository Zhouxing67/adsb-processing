import { useState } from 'react';
import type { FlightCatalogue } from '@/api/types';
import { FlightFilterBar } from '@/features/flights/FlightFilterBar';
import { buildFlightFilterChips, countAdvancedFlightFilters } from '@/features/flights/flightFilterHelpers';
import { defaultFlightFilters } from '@/state/flights/storage';

const catalogue = { dataset_max_points: 100, stand_options: ['010'], runway_options: ['09'] } as FlightCatalogue;

export function FilteringHarness() {
  const [filters, setFilters] = useState(defaultFlightFilters);
  const [error, setError] = useState('');
  const [commits, setCommits] = useState(0);
  const activeChips = buildFlightFilterChips(filters, catalogue.dataset_max_points, [], patch => {
    setFilters(current => ({ ...current, ...patch }));
    setError('');
  });
  const advancedActiveCount = countAdvancedFlightFilters(filters, catalogue.dataset_max_points);
  return <>
    <FlightFilterBar filters={filters} catalogue={catalogue} standClusters={[]} issueCount={0}
      advancedActiveCount={advancedActiveCount} activeChips={activeChips} error={error} onError={setError}
      onApply={next => { setFilters(next); setError(''); setCommits(value => value + 1); }}
      onReset={() => { setFilters(defaultFlightFilters); setError(''); }} />
    <output data-testid="filter-commits">{commits}</output>
    <output data-testid="route-library-status">{filters.routeLibraryStatus}</output>
    <output data-testid="decoded-od-type">{filters.decodedOdType}</output>
  </>;
}
