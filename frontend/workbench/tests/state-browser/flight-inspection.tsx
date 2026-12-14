import { api } from '@/api/client';
import { useMapFocus } from '@/features/map/useMapFocus';
import { DEFAULT_CAMERA } from '@/features/map/deckViewport';
import type { MapRouteEntry } from '@/api/types';
import type { FlightInspection } from '@/features/flights/useFlightInspection';
import { memo, useCallback, useRef, useState } from 'react';
import { FlightPanel } from '@/features/flights/FlightPanel';
import { MapSelectionRail } from '@/features/flights/MapSelectionRail';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { useFlightPanelController } from '@/features/flights/useFlightPanelController';
import { useFlightInspection } from '@/features/flights/useFlightInspection';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { createMapFocusHistory } from '@/state/map/useMapCameraStore';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { mapActions } from '@/state/map/mapActions';

const noop = async () => {};
const viewport = () => ({ width: 800, height: 600 });
const CameraProbe = memo(function CameraProbe({ projection }: { projection: FlightInspection['projection'] }) {
  const renders = useRef(0);
  renders.current++;
  const flightsRef = useRef(new Map());
  flightsRef.current = projection?.visibleEntries ?? new Map();
  const routesRef = useRef(new Map<string, MapRouteEntry>());
  const zoomLockedRef = useRef(false);
  const [camera, updateCamera] = useState(DEFAULT_CAMERA);
  const [history] = useState(createMapFocusHistory);
  useMapFocus({ history, flightsRef, routesRef, zoomLockedRef, getViewportSize: viewport, updateCamera,
    focusFlightRequest: projection?.focusRequest, fitMapVersion: 0, fitRoutesVersion: 0 });
  return <>
    <output data-testid="camera">{JSON.stringify(camera)}</output>
    <output data-testid="projection-renders">{renders.current}</output>
    <button onClick={() => updateCamera(current => ({ ...current, longitude: 110, zoom: 12 }))}>pan camera</button>
  </>;
});
export function FlightInspectionHarness() {
  const [, render] = useState(0);
  const [layout, setLayout] = useState('table');
  const openLayout = useCallback(() => setLayout('map,flights'), []);
  const state = useWorkbenchState();
  const controller = useFlightPanelController({ active: true, splitView: true, onOpenDetail: noop, submitMatches: async (...args) => { await api.submitMatches(...args); } });
  const inspection = useFlightInspection(controller, openLayout);
  const background = useMapLayerStore(store => store.flightsLayer.entries.has('BACKGROUND'));
  return <>
    <CameraProbe projection={inspection.projection} />
    <button onClick={() => render(value => value + 1)}>unrelated render</button>
    <output data-testid="inspection-layout">{layout}</output>
    <output data-testid="inspection-current">{inspection.currentKey}</output>
    <output data-testid="inspection-isolated">{inspection.showAllPage ? 'all' : inspection.currentKey}</output>
    <output data-testid="manual-keys">{[...useMapLayerStore(store => store.flightsLayer.entries).keys()].join(',')}</output>
    <output data-testid="focus-seq">{inspection.projection?.focusRequest?.seq ?? 0}</output>
    <output data-testid="visible-keys">{[...inspection.projection?.visibleEntries.keys() ?? []].join(',')}</output>
    <output data-testid="inspection-background">{String(background)}</output>
    <button onClick={() => { mapActions.setFlight({ key: 'BACKGROUND', value: { label: 'background' } }); useFlightInspectionStore.getState().select('BACKGROUND'); }}>add background</button>
    <button onClick={() => controller.applyFilters({ ...controller.filters, query: 'B' })}>filter B</button>
    <div style={{ display: 'flex', height: 650 }}>
      <aside data-testid="inspection-rail" style={{ display: 'flex', flexDirection: 'column', width: 260 }}>
        {<MapSelectionRail flightInspection={inspection} state={{ ...state!, edges: state?.edges ?? { type: 'FeatureCollection', features: [] } }}
          layers={{} as never} onLayers={() => {}} splitView onOpenDetail={noop} />}
      </aside>
      <div style={{ position: 'relative', flex: 1 }}>
        <FlightPanel progress={null}
          controller={controller} inspection={inspection} />
      </div>
    </div>
  </>;
}
