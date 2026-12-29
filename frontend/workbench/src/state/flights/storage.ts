import type {
  DECODED_OD_FILTER_LABELS,
  MATCH_CONFLICT_LABELS,
  ROUTE_LIBRARY_FILTER_LABELS,
} from '@/domain/palette';
import type { surfaceTurnaroundFilterLabels } from '@/domain/statusPresentation';

export type SurfaceSampleTierKey =
  | 'priority'
  | 'estimated'
  | 'turnaround_check'
  | 'block_check'
  | 'missing_duration'
  | 'shared_track';

export interface FlightFilters {
  query: string;
  routeId: string;
  movement: string;
  status: string;
  failureType: string;
  conflictType: keyof typeof MATCH_CONFLICT_LABELS | '';
  decodedOdType: keyof typeof DECODED_OD_FILTER_LABELS | '';
  clusterIds: number[];
  minimum: number;
  maximum: number | null;
  stands: string[];
  runways: string[];
  start: string;
  end: string;
  issues: boolean;
  routeLibraryStatus: keyof typeof ROUTE_LIBRARY_FILTER_LABELS | '';
  invalidStand: boolean;
  sampleTier: SurfaceSampleTierKey | '';
  turnaroundStatus: keyof typeof surfaceTurnaroundFilterLabels | '';
  releasedInferenceOnly: boolean;
  standCandidateOnly: boolean;
}

export type FlightSortColumn = 'flight_number' | 'stand' | 'runway' | 'point_count' | 'start_time';

export const defaultFlightFilters: FlightFilters = {
  query: '',
  routeId: '',
  movement: '',
  status: '',
  failureType: '',
  conflictType: '',
  decodedOdType: '',
  clusterIds: [],
  minimum: 0,
  maximum: null,
  stands: [],
  runways: [],
  start: '',
  end: '',
  issues: false,
  routeLibraryStatus: '',
  invalidStand: false,
  sampleTier: '',
  turnaroundStatus: '',
  releasedInferenceOnly: false,
  standCandidateOnly: false,
};
