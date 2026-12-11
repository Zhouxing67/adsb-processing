import { create } from 'zustand';
import type { MapCameraState } from '@/domain/mapCamera';
import type { FocusFeatureRequest } from '@/state/workbench/types';
import type { FocusRequest } from './mapLayerCollection';

export interface TrafficFocusState {
  scope: string;
  request?: FocusRequest | null;
  fitVersion: number;
  pending: { key?: string } | null;
}
export interface MapFocusHistory {
  feature?: FocusFeatureRequest | null;
  flights: { current: TrafficFocusState | null };
  routes: { current: TrafficFocusState | null };
}
export const createMapFocusHistory = (): MapFocusHistory => ({ flights: { current: null }, routes: { current: null } });

/** Camera and consumed focus commands survive moving the canvas between panes. */
export const useMapCameraStore = create<{ camera: MapCameraState | null; focusHistory: MapFocusHistory }>(() => ({
  camera: null, focusHistory: createMapFocusHistory(),
}));
