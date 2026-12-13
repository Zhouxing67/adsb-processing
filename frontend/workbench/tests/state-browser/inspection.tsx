import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { selectMapCategory } from '@/state/flights/useMapViewStore';
import { useRouteTableInspection } from '@/features/routes/useRouteTableInspection';
import { useCallback } from 'react';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import { MapRouteList } from '@/features/flights/MapRouteList';
import type { MapRouteEntry, RouteGeometry } from '@/api/types';
import { routeQueryKeys } from '@/api/routeQueries';
import { useState } from 'react';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import { useRouteAnomalies } from '@/state/routes/useRouteAnomalies';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useRouteLibraryController } from '@/features/routes/useRouteLibraryController';
import { useUpdateRouteReview } from '@/features/routes/useRouteReviewMutations';
import { useQueryClient } from '@tanstack/react-query';
import { flightQueryKeys } from '@/api/flightQueries';
import { mapActions } from '@/state/map/mapActions';

export function InspectionHarness() {
  const status = useStatusStore(store => store.status);
  const [railOpen, setRailOpen] = useState(false);
  const isolated = useRouteTableInspectionStore(store => store.currentKey);
  const library = useRouteLibraryController(false, true);
  const inspection = useRouteTableInspection(library, useCallback(() => {}, []));
  const anomalyIds = useRouteInspectionStore(store => store.anomalyRouteIds);
  const comparison = useRouteComparison();
  const [referenceSnapshot, setReferenceSnapshot] = useState<typeof comparison | null>(null);
  const [renderCount, setRenderCount] = useState(0);
  const anomalies = useRouteAnomalies();
  const review = useUpdateRouteReview();
  const client = useQueryClient();
  const railEntries: Array<[string, MapRouteEntry]> = ['R1', 'R2'].map((key, index) => [key, {
    label: key, slot: index,
    geometry: client.getQueryData<RouteGeometry>(routeQueryKeys.geometry(key))!,
  }]);
  return <div data-shortcut-context="map">
    <output data-testid="inspection-status">{status}</output>
    <button onClick={() => {
      for (const [key] of railEntries) {
        client.setQueryData(routeQueryKeys.geometry(key), {
          route: { route_id: key, status: 'candidate', total_length_m: 100, flight_count: 0, note: null },
          path: { type: 'FeatureCollection', features: [] },
        });
        mapActions.setRoute({ routeId: key, value: { label: key } });
      }
      useRouteTableInspectionStore.getState().select('R1');
      selectMapCategory('routes');
      setRailOpen(true);
    }}>open inspection rail</button>
    <output data-testid="isolated-route">{isolated}</output>
    {railOpen && <MapRouteList tableInspection={inspection} splitView />}

    <button onClick={() => library.batch.mergeSelectedIds(['R1'])}>select anomaly route</button>
    <button onClick={() => library.detectSelectedAnomalies()}>run anomaly detection</button>
    <output data-testid="anomaly-selection-blocked">{String(library.selectionBlocked)}</output>
    <output data-testid="selected-anomaly-ids">{anomalyIds?.join(',') ?? ''}</output>
    <button onClick={() => setReferenceSnapshot(comparison)}>capture references</button>
    <button onClick={() => setRenderCount(count => count + 1)}>rerender</button>
    <output data-testid="render-count">{renderCount}</output>
    <output data-testid="trajectory-reference-stable">{String(referenceSnapshot?.trajectories === comparison.trajectories)}</output>
    <output data-testid="pending-reference-stable">{String(referenceSnapshot?.pendingFlightKeys === comparison.pendingFlightKeys)}</output>
    <output data-testid="keys-reference-stable">{String(referenceSnapshot?.flightKeys === comparison.flightKeys)}</output>
    <button onClick={() => routeInspectionActions.selectComparison('A')}>compare A</button>
    <button onClick={() => routeInspectionActions.selectComparison('B')}>compare B</button>
    <button onClick={() => routeInspectionActions.selectComparison('A', ['A1'])}>select manual A1</button>
    <output data-testid="comparison-error">{comparison.error?.message ?? ''}</output>
    <button onClick={() => routeInspectionActions.inspectFlights('B')}>inspect B</button>
    <button onClick={() => routeInspectionActions.inspectFlights('A')}>inspect A</button>
    <button onClick={() => mapActions.clearRoutes()}>clear routes</button>
    <button onClick={() => void client.invalidateQueries({ queryKey: flightQueryKeys.geometries() })}>refresh geometry</button>
    <button onClick={() => routeInspectionActions.selectAnomalies(['R1'])}>detect anomalies</button>
    <button onClick={() => review.mutate({ routeId: 'R1', status: 'verified' })}>verify route</button>
    <output data-testid="comparison-route">{comparison.routeId ?? ''}</output>
    <output data-testid="comparison-keys">{[...comparison.trajectories.keys()].join(',')}</output>
    <output data-testid="comparison-status">{[...comparison.trajectories.values()].map(entry => entry.geometry.match.status).join(',')}</output>
    <output data-testid="anomaly-status">{anomalies.data?.items[0]?.status ?? ''}</output>
    <output data-testid="anomaly-fetching">{String(anomalies.isFetching)}</output>
  </div>;
}
