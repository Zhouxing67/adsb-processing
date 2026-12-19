import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { RouteFlightsPanel } from '@/features/routes/RouteFlightsPanel';
import { FeatureDetails } from '@/features/surface/FeatureDetails';
import { StandClusterReviewPanel } from '@/features/surface/StandClusterReviewPanel';
import { formatClusterLabel } from '@/domain/features';
import type { useStandFocusActions } from './useStandFocusActions';

export function FlightRightRail({ splitView, onOpenFlightDetail, focus }: {
  splitView: boolean; onOpenFlightDetail(key: string): Promise<void>;
  focus: ReturnType<typeof useStandFocusActions>;
}) {
  const { reviewedCluster, reviewedClusterEdges } = focus;
  const inspectedRouteId = useRouteInspectionStore(store => store.inspectedRouteId);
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
  if (selectedFeature && detailsOpen) return <FeatureDetails
    backLabel={reviewedCluster ? formatClusterLabel(reviewedCluster) : undefined}
    onBack={reviewedCluster ? () => surfaceBrowseActions.selectFeature({ value: null }) : undefined} />;
  if (reviewedCluster) return <StandClusterReviewPanel cluster={reviewedCluster} edges={reviewedClusterEdges}
    onSelectEdge={edge => surfaceBrowseActions.selectFeature({ value: edge, focus: true })}
    onFocusEdge={surfaceBrowseActions.focusFeature} onClose={() => focus.handleReviewCluster(null)} />;
  return null;
}
