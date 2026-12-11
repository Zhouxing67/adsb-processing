import { useSyncExternalStore } from 'react';
import { getMapLabelStyle, subscribeMapLabelStyle } from './mapLabelStyle';

/** Resolve once per style change, never once per map frame. */
export function useMapLabelStyle() {
  return useSyncExternalStore(subscribeMapLabelStyle, getMapLabelStyle);
}
