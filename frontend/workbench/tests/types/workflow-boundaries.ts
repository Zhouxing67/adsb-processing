import type { GraphPostPath, GraphPostInput } from '../../src/api/client';
import type { useGraphWorkspaceLayout, useFlightWorkspaceLayout } from '../../src/app/useWorkspaceLayout';

type Assert<T extends true> = T;
export type GraphCommandsRemainAvailable = Assert<
  '/api/undo' | '/api/save' | '/api/draw-connection' extends GraphPostPath ? true : false>;
export type FlightCommandsAreExcluded = Assert<
  Extract<GraphPostPath, '/api/matches' | '/api/routes/detect-anomalies' | '/api/od-backfill'> extends never ? true : false>;
export type GraphInputsRemainTyped = Assert<GraphPostInput<'/api/draw-connection'> extends { start: string } ? true : false>;
export type GraphLayoutHasNoFlightState = Assert<
  Extract<keyof ReturnType<typeof useGraphWorkspaceLayout>, 'splitViews' | 'draggedView' | 'openObservation' | 'openFlightInspection'> extends never ? true : false>;
export type FlightLayoutHasNoGraphEditing = Assert<
  Extract<keyof ReturnType<typeof useFlightWorkspaceLayout>, 'graphEditing' | 'setGraphEditing'> extends never ? true : false>;
