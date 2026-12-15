import {
  invalidateAfterFlightFieldUpdate,
  updateRunwaysInBatches,
  updateStandsInBatches,
} from '@/api/flightQueries';
import type { FlightFieldUpdateDefinition } from './flightFieldUpdateProcess';

export const standFieldUpdate: FlightFieldUpdateDefinition<string | null> = {
  label: '机位',
  normalize: value => value?.trim() || null,
  updateMany: updateStandsInBatches,
  refresh: invalidateAfterFlightFieldUpdate,
};

export const runwayFieldUpdate: FlightFieldUpdateDefinition<string | null> = {
  label: '跑道',
  normalize: value => value?.trim().toUpperCase() || null,
  updateMany: updateRunwaysInBatches,
  refresh: invalidateAfterFlightFieldUpdate,
};
