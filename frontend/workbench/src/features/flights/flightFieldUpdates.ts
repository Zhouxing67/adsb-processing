import { api } from '@/api/client';
import {
  invalidateAfterFlightFieldUpdate,
  updateRunwaysInBatches,
  updateStandsInBatches,
} from '@/api/flightQueries';
import type { FlightFieldUpdateDefinition } from './flightFieldUpdateProcess';

export const standFieldUpdate: FlightFieldUpdateDefinition<string | null> = {
  label: '机位',
  normalize: value => value?.trim() || null,
  updateOne: api.updateStand,
  updateMany: updateStandsInBatches,
  refresh: invalidateAfterFlightFieldUpdate,
};

export const runwayFieldUpdate: FlightFieldUpdateDefinition<string | null> = {
  label: '跑道',
  normalize: value => value?.trim().toUpperCase() || null,
  updateOne: api.updateRunway,
  updateMany: updateRunwaysInBatches,
  refresh: invalidateAfterFlightFieldUpdate,
};
