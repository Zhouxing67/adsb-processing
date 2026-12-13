import type { MATCH_CONFLICT_LABELS } from '@/domain/palette';

export interface FlightFilters {
  query: string;
  routeId: string;
  movement: string;
  status: string;
  failureType: string;
  conflictType: keyof typeof MATCH_CONFLICT_LABELS | '';
  clusterIds: number[];
  minimum: number;
  maximum: number | null;
  stands: string[];
  runways: string[];
  start: string;
  end: string;
  issues: boolean;
  rejectedRoutes: boolean;
  invalidStand: boolean;
}

export type FlightSortColumn = 'point_count' | 'start_time';

export const defaultFlightFilters: FlightFilters = {
  query: '',
  routeId: '',
  movement: '',
  status: '',
  failureType: '',
  conflictType: '',
  clusterIds: [],
  minimum: 0,
  maximum: null,
  stands: [],
  runways: [],
  start: '',
  end: '',
  issues: false,
  rejectedRoutes: false,
  invalidStand: false,
};
