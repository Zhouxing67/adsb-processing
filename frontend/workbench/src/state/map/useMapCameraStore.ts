import { create } from 'zustand';
import type { MapCameraState } from '@/domain/mapCamera';

/** Preserve the viewport when the workspace moves the map into another pane. */
export const useMapCameraStore = create<{ camera: MapCameraState | null }>(() => ({ camera: null }));
