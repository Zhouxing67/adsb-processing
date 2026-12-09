import { useState } from 'react';
import type { FlightCatalogue } from '@/api/types';
import { FlightFilterBar } from '@/features/flights/FlightFilterBar';
import { defaultFlightFilters } from '@/state/flights/storage';

const catalogue = { dataset_max_points: 100, stand_options: ['010'], runway_options: ['09'] } as FlightCatalogue;

export function FilteringHarness() {
  const [filters, setFilters] = useState(defaultFlightFilters);
  const [error, setError] = useState('');
  const [commits, setCommits] = useState(0);
  return <>
    <FlightFilterBar filters={filters} catalogue={catalogue} standClusters={[]} issueCount={0}
      advancedActiveCount={0} activeChips={[]} error={error} onError={setError}
      onApply={next => { setFilters(next); setError(''); setCommits(value => value + 1); }}
      onReset={() => setFilters(defaultFlightFilters)} />
    <output data-testid="filter-commits">{commits}</output>
  </>;
}
