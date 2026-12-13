import { useEffect, useRef } from 'react';
import type { TrafficFocusState } from '@/state/map/useMapCameraStore';
import type { FocusRequest } from '@/state/map/mapLayerCollection';
import { computeGeoJsonEntriesBounds } from './pathOverlay';
import { fitBoundsToCamera, type MapCameraState } from './deckViewport';

/** Consume commands once, retaining pending focus across geometry loading and canvas remounts. */
export function useTrafficFocus<T>({ entries, targetEntries, request, fitVersion, scope, enabled, getGeometry, memory, viewportSize,
  zoomLocked, getViewportSize, updateCamera, singleMaxZoom, allMaxZoom }: {
  entries: Map<string, T>; targetEntries?: Map<string, T>; request?: FocusRequest | null; fitVersion: number;
  scope: string; enabled: boolean; getGeometry(entry: T): unknown; memory?: { current: TrafficFocusState | null }; viewportSize?: { width: number; height: number };
  zoomLocked: { current: boolean }; getViewportSize(): { width: number; height: number };
  updateCamera(updater: (current: MapCameraState) => MapCameraState): void;
  singleMaxZoom: number; allMaxZoom: number;
}) {
  const local = useRef<TrafficFocusState | null>(null);
  const state = memory ?? local;
  useEffect(() => {
    const previous = state.current;
    const changedSource = previous !== null && previous.scope !== scope;
    const newFit = fitVersion > 0 && previous?.fitVersion !== fitVersion;
    const newRequest = request != null && previous?.request !== request;
    const cancelled = !request && previous?.pending?.key != null;
    const pending = changedSource || !enabled || (cancelled && !newFit) ? null
      : newRequest ? { key: request.key } : newFit ? {} : previous?.pending ?? null;
    state.current = { scope, request, fitVersion, pending };
    if (!pending || !enabled) return;
    // A missing target is pending, never an implicit fit of unrelated entries.
    const candidates = pending.key ? targetEntries ?? entries : entries;
    if (pending.key && !candidates.has(pending.key)) return;
    const bounds = computeGeoJsonEntriesBounds(candidates, pending.key, getGeometry);
    if (!bounds) return;
    const { width, height } = getViewportSize();
    if (width <= 0 || height <= 0) return;
    state.current.pending = null;
    if (zoomLocked.current) {
      updateCamera(current => ({ ...current, longitude: (bounds.minLng + bounds.maxLng) / 2,
        latitude: (bounds.minLat + bounds.maxLat) / 2 }));
    } else {
      const next = fitBoundsToCamera(bounds, width, height, { padding: 55,
        maxZoom: pending.key ? singleMaxZoom : allMaxZoom });
      updateCamera(() => next);
    }
  }, [entries, targetEntries, request, fitVersion, scope, enabled, getGeometry, state, viewportSize, zoomLocked,
    getViewportSize, updateCamera, singleMaxZoom, allMaxZoom]);
}
