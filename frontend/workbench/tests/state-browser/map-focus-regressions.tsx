import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Button } from '../../src/components/ui/button';
import { useMapFocus } from '../../src/features/map/useMapFocus';
import { DEFAULT_CAMERA } from '../../src/features/map/deckViewport';
import type { MapCameraState } from '../../src/domain/mapCamera';
import type { MapFlightEntry, MapRouteEntry } from '../../src/api/types';
import { useMapCameraStore } from '../../src/state/map/useMapCameraStore';
import type { FocusFeatureRequest } from '../../src/state/workbench/types';
import type { FocusRequest } from '../../src/state/map/mapLayerCollection';

const kind = new URLSearchParams(location.search).get('kind') ?? 'feature';
function MapProbe({ request, feature, missing, size, updateCamera }: {
  request: FocusRequest; feature: FocusFeatureRequest; missing: boolean; size: { width: number; height: number };
  updateCamera(updater: (camera: MapCameraState) => MapCameraState): void;
}) {
  const [ready, setReady] = useState(false);
  const sizeRef = useRef(size); sizeRef.current = size;
  const viewport = useCallback(() => sizeRef.current, []);
  const entries = useMemo(() => {
    const flights = new Map<string, MapFlightEntry>();
    const routes = new Map<string, MapRouteEntry>();
    for (const [key, x, y] of [['A', 1, 1], ['B', 30, 20]] as const) {
      if (missing && key === 'B') continue;
      const path = { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {},
        geometry: { type: 'LineString', coordinates: [[x, y], [x + 1, y + 1]] } }] };
      flights.set(key, { geometry: { flight: path } as MapFlightEntry['geometry'], label: key, slot: 0, trajectoryVisible: true, pathVisible: false });
      routes.set(key, { geometry: { path } as MapRouteEntry['geometry'], label: key, slot: 0, visible: true });
    }
    return { flights, routes };
  }, [missing]);
  const flightsRef = useRef(entries.flights); flightsRef.current = entries.flights;
  const routesRef = useRef(entries.routes); routesRef.current = entries.routes;
  const zoomLockedRef = useRef(false);
  useMapFocus({ history: useMapCameraStore.getState().focusHistory, flightsRef, routesRef, zoomLockedRef,
    getViewportSize: viewport, viewportSize: size, updateCamera, fitMapVersion: 0, fitRoutesVersion: 0,
    focusFeatureRequest: kind === 'feature' ? feature : undefined,
    focusFlightRequest: kind === 'flights' ? request : undefined,
    focusRouteRequest: kind === 'routes' ? request : undefined });
  useEffect(() => { setReady(true); }, []);
  return <output data-testid="mounted">{ready ? 'map' : 'mounting'}</output>;
}
function Harness() {
  const [mounted, setMounted] = useState(true);
  const [size, setSize] = useState(new URLSearchParams(location.search).has('zero-viewport') ? { width: 0, height: 0 } : { width: 800, height: 600 });
  const [target, setTarget] = useState({ key: 'A', seq: 1 });
  const [missing, setMissing] = useState(false);
  const [camera, setCamera] = useState(DEFAULT_CAMERA);
  const updateCamera = useCallback((updater: (camera: MapCameraState) => MapCameraState) => {
    const next = updater(useMapCameraStore.getState().camera ?? DEFAULT_CAMERA);
    useMapCameraStore.setState({ camera: next }); setCamera(next);
  }, []);
  const feature = useMemo<FocusFeatureRequest>(() => ({ seq: target.seq, feature: {
    geometry: { type: 'Point', coordinates: target.key === 'A' ? [1, 1] : [30, 20] } } }), [target]);
  return <>
    <Button onClick={() => setSize({ width: 800, height: 600 })}>show viewport</Button>
    <Button onClick={() => setMounted(value => !value)}>toggle map</Button>
    <Button onClick={() => setTarget(previous => ({ key: 'B', seq: previous.seq + 1 }))}>focus B</Button>
    <Button onClick={() => updateCamera(value => ({ ...value, longitude: 110, latitude: 40, zoom: 12 }))}>pan</Button>
    <Button onClick={() => setMissing(true)}>hide geometry</Button><Button onClick={() => setMissing(false)}>load geometry</Button>
    <output data-testid="camera">{JSON.stringify(camera)}</output>
    {mounted && <MapProbe request={target} feature={feature} missing={missing} size={size} updateCamera={updateCamera} />}
  </>;
}
createRoot(document.getElementById('root')!).render(<Harness />);
