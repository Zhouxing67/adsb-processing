import { api } from '@/api/client';
import { invalidateAfterFlightFieldUpdate, updateStandsInBatches } from '@/api/flightQueries';
import type { FlightFieldUpdateDefinition } from './flightFieldUpdateProcess';

export const standFieldUpdate: FlightFieldUpdateDefinition<string | null> = {
  label: '机位',
  normalize: value => value?.trim() || null,
  updateOne: api.updateStand,
  updateMany: updateStandsInBatches,
  refresh: invalidateAfterFlightFieldUpdate,
};
