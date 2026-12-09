import { useState } from 'react';
import { useRouteComparison } from '@/state/routes/useRouteComparison';
import { useRouteComparisonOverlay } from '@/features/routes/useRouteComparisonOverlay';
import { useRouteAnomalies } from '@/state/routes/useRouteAnomalies';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { useRouteLibraryController } from '@/features/routes/useRouteLibraryController';
import { useUpdateRouteReview } from '@/features/routes/useRouteReviewMutations';
import { useQueryClient } from '@tanstack/react-query';
import { flightQueryKeys } from '@/api/flightQueries';
import { mapActions } from '@/state/map/mapActions';

export function InspectionHarness() {
  const library = useRouteLibraryController(false, true);
  const anomalyIds = useRouteInspectionStore(store => store.anomalyRouteIds);
  const comparison = useRouteComparison();
  const [referenceSnapshot, setReferenceSnapshot] = useState<typeof comparison | null>(null);
  const [renderCount, setRenderCount] = useState(0);
  const overlay = useRouteComparisonOverlay();
  const anomalies = useRouteAnomalies();
  const review = useUpdateRouteReview();
  const client = useQueryClient();
  return <>
    <button onClick={() => library.batch.mergeSelectedIds(['R1'])}>select anomaly route</button>
    <button onClick={() => library.detectSelectedAnomalies()}>run anomaly detection</button>
    <output data-testid="selected-anomaly-ids">{anomalyIds?.join(',') ?? ''}</output>
    <button onClick={() => setReferenceSnapshot(comparison)}>capture references</button>
    <button onClick={() => setRenderCount(count => count + 1)}>rerender</button>
    <output data-testid="render-count">{renderCount}</output>
    <output data-testid="trajectory-reference-stable">{String(referenceSnapshot?.trajectories === comparison.trajectories)}</output>
    <output data-testid="pending-reference-stable">{String(referenceSnapshot?.pendingFlightKeys === comparison.pendingFlightKeys)}</output>
    <output data-testid="keys-reference-stable">{String(referenceSnapshot?.flightKeys === comparison.flightKeys)}</output>
    <button onClick={() => overlay.overlayTopFlights('A')}>compare A</button>
    <button onClick={() => overlay.overlayTopFlights('B')}>compare B</button>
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
  </>;
}
