export interface FlightFilters {
  query: string;
  routeId: string;
  movement: string;
  status: string;
  failureType: string;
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

export interface StoredDisplay {
  key: string;
  label: string;
  slot: number;
  trajectoryVisible: boolean;
  pathVisible: boolean;
}

export type FlightSortColumn = 'point_count' | 'start_time';

export interface StoredFlightState {
  filters?: Partial<FlightFilters>;
  page?: number;
  pageSize?: number;
  sortBy?: FlightSortColumn | null;
  sortDir?: 'asc' | 'desc';
  matchSelection?: string[];
  displayed?: StoredDisplay[];
}

export const defaultFlightFilters: FlightFilters = {
  query: '',
  routeId: '',
  movement: '',
  status: '',
  failureType: '',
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

function getStorageKey(): string {
  const session = new URLSearchParams(location.search).get('session') || 'default';
  return `airport-flight-workbench:${session}`;
}

export function readStoredFlightState(): StoredFlightState {
  try {
    return JSON.parse(sessionStorage.getItem(getStorageKey()) || '{}') as StoredFlightState;
  } catch {
    return {};
  }
}

export function writeStoredFlightState(value: StoredFlightState): void {
  try {
    sessionStorage.setItem(getStorageKey(), JSON.stringify(value));
  } catch {
    /* storage is optional */
  }
}

export function patchStoredFlightState(patch: Partial<StoredFlightState>): void {
  const current = readStoredFlightState();
  writeStoredFlightState({ ...current, ...patch });
}
