import { useRouteAnomalies } from '@/state/routes/useRouteAnomalies';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { RouteFlightsPanel } from '@/features/routes/RouteFlightsPanel';
import { RouteAnomaliesPanel } from '@/features/routes/RouteAnomaliesPanel';
import { RouteCoveragePanel } from '@/features/routes/RouteCoveragePanel';
import { FeatureDetails } from '@/features/surface/FeatureDetails';
import { StandClusterReviewPanel } from '@/features/surface/StandClusterReviewPanel';
import { formatClusterLabel } from '@/domain/features';
import type { useStandFocusActions } from './useStandFocusActions';

export function FlightRightRail({ splitView, onOpenFlightDetail, focus, onClearInspectedClusterEdges }: {
  splitView: boolean; onOpenFlightDetail(key: string): Promise<void>;
  focus: ReturnType<typeof useStandFocusActions>; onClearInspectedClusterEdges(): void;
}) {
  const { reviewedCluster, reviewedClusterEdges, handleFocusStand: onFocusStand, handleFocusCluster: onFocusCluster } = focus;
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
  const anomaliesOpen = useRouteInspectionStore(store => store.anomaliesOpen);
  const coverageOpen = useRouteInspectionStore(store => store.coverageOpen);
  const routeAnomalyResult = useRouteAnomalies().data;
  const selectedFeature = useSurfaceBrowseStore(store => store.selected);
  const detailsOpen = useSurfaceBrowseStore(store => store.detailsOpen);
  if (inspectedRouteId) {
    return (
      <RouteFlightsPanel
        routeId={inspectedRouteId}
        splitView={splitView}
        onOpenDetail={onOpenFlightDetail}
        onClose={() => routeInspectionActions.inspectFlights(null)}
      />
    );
  }
  if (anomaliesOpen && routeAnomalyResult) {
    return (
      <RouteAnomaliesPanel
        result={routeAnomalyResult}
        splitView={splitView}
        onClose={() => routeInspectionActions.setPanel({ panel: 'anomaliesOpen', value: false })}
      />
    );
  }
  if (coverageOpen) {
    return (
      <RouteCoveragePanel
        onFocusStand={onFocusStand}
        onFocusCluster={onFocusCluster}
        onClose={() => {
          onClearInspectedClusterEdges();
          routeInspectionActions.setPanel({ panel: 'coverageOpen', value: false });
        }}
      />
    );
  }
  if (selectedFeature && detailsOpen) return <FeatureDetails
    backLabel={reviewedCluster ? formatClusterLabel(reviewedCluster) : undefined}
    onBack={reviewedCluster ? () => surfaceBrowseActions.selectFeature({ value: null }) : undefined} />;
  if (reviewedCluster) return <StandClusterReviewPanel cluster={reviewedCluster} edges={reviewedClusterEdges}
    onSelectEdge={edge => surfaceBrowseActions.selectFeature({ value: edge, focus: true })}
    onFocusEdge={surfaceBrowseActions.focusFeature} onClose={() => focus.handleReviewCluster(null)} />;
  return null;
}
