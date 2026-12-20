import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { FeatureDetails } from '@/features/surface/FeatureDetails';
import { StandClusterReviewPanel } from '@/features/surface/StandClusterReviewPanel';
import { formatClusterLabel } from '@/domain/features';
import type { useStandFocusActions } from './useStandFocusActions';

export function useSurfaceInspector(focus: ReturnType<typeof useStandFocusActions>) {
  const selected = useSurfaceBrowseStore(store => store.selected);
  const version = useSurfaceBrowseStore(store => store.selectionVersion);
  const { reviewedCluster, reviewedClusterEdges } = focus;
  if (selected) return {
    id: 'feature:' + version,
    content: <FeatureDetails feature={selected}
      backLabel={reviewedCluster ? formatClusterLabel(reviewedCluster) : undefined}
      onBack={reviewedCluster ? () => surfaceBrowseActions.selectFeature({ value: null }) : undefined} />,
  };
  if (reviewedCluster) return {
    id: 'cluster:' + reviewedCluster.c_id + ':' + version,
    content: <StandClusterReviewPanel key={reviewedCluster.c_id} cluster={reviewedCluster} edges={reviewedClusterEdges}
      onSelectEdge={edge => surfaceBrowseActions.selectFeature({ value: edge, focus: true })}
      onFocusEdge={surfaceBrowseActions.focusFeature} onClose={() => focus.handleReviewCluster(null)} />,
  };
  return null;
}
