import { create } from 'zustand';
import type { MapCameraState } from '@/domain/mapCamera';

/** Shared camera state survives moving the canvas between panes. */
export const useMapCameraStore = create<{ camera: MapCameraState | null }>(() => ({ camera: null }));
