import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { FeatureDetails } from '@/features/surface/FeatureDetails';
import { StandClusterReviewPanel } from '@/features/surface/StandClusterReviewPanel';
import { formatClusterLabel } from '@/domain/features';
import type { useStandFocusActions } from './useStandFocusActions';

export function FlightRightRail({ focus }: { focus: ReturnType<typeof useStandFocusActions> }) {
  const { reviewedCluster, reviewedClusterEdges } = focus;
  const selectedFeature = useSurfaceBrowseStore(store => store.selected);
  const detailsOpen = useSurfaceBrowseStore(store => store.detailsOpen);
  if (selectedFeature && detailsOpen) return <FeatureDetails
    backLabel={reviewedCluster ? formatClusterLabel(reviewedCluster) : undefined}
    onBack={reviewedCluster ? () => surfaceBrowseActions.selectFeature({ value: null }) : undefined} />;
  if (reviewedCluster) return <StandClusterReviewPanel cluster={reviewedCluster} edges={reviewedClusterEdges}
    onSelectEdge={edge => surfaceBrowseActions.selectFeature({ value: edge, focus: true })}
    onFocusEdge={surfaceBrowseActions.focusFeature} onClose={() => focus.handleReviewCluster(null)} />;
  return null;
}
