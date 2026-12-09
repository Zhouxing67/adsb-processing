import type { OD_FIELD_LABELS, OD_STATE_LABELS, MATCH_CONFLICT_LABELS } from '@/domain/palette';

export interface FlightFilters {
  query: string;
  routeId: string;
  movement: string;
  status: string;
  failureType: string;
  odField: keyof typeof OD_FIELD_LABELS | '';
  odState: keyof typeof OD_STATE_LABELS | '';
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

export interface StoredFlightState {
  filters?: Partial<FlightFilters>;
  page?: number;
  pageSize?: number;
  sortBy?: FlightSortColumn | null;
  sortDir?: 'asc' | 'desc';
}

export const defaultFlightFilters: FlightFilters = {
  query: '',
  routeId: '',
  movement: '',
  status: '',
  failureType: '',
  odField: '',
  odState: '',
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

const STORAGE_KEY = 'airport-flight-workbench';

export function readStoredFlightState(): StoredFlightState {
  try {
    return JSON.parse(sessionStorage.getItem(STORAGE_KEY) || '{}') as StoredFlightState;
  } catch {
    return {};
  }
}

export function writeStoredFlightState(value: StoredFlightState): void {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(value));
  } catch {
    /* storage is optional */
  }
}

export function patchStoredFlightState(patch: Partial<StoredFlightState>): void {
  const current = readStoredFlightState();
  writeStoredFlightState({ ...current, ...patch });
}
