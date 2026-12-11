import { surfaceBrowseActions } from '@/state/map/useSurfaceBrowseStore';
import type { SelectedFeature } from '@/api/types';
import { isNodeFeature } from '@/domain/features';
import type { AngleMeasureEdge } from '@/features/surface/TopologyPanel';
import { EMPTY_MAP_HIGHLIGHT } from '@/features/map/types';
import type { MapHighlightState } from '@/features/map/types';
import { showStatus } from '@/state/notifications/useStatusStore';
import { useCallback, useEffect, useRef, useState } from 'react';

export function useTopologySession(topologyOpen: boolean) {
  const [angleMeasureActive, setAngleMeasureActive] = useState(false);
  const [angleEdges, setAngleEdges] = useState<AngleMeasureEdge[]>([]);
  const [mapHighlight, setMapHighlight] = useState<MapHighlightState>(EMPTY_MAP_HIGHLIGHT);
  const [reviewedClusterId, setReviewedClusterId] = useState<number | null>(null);

  const prevTopologyOpenRef = useRef(topologyOpen);
  useEffect(() => {
    const wasOpen = prevTopologyOpenRef.current;
    prevTopologyOpenRef.current = topologyOpen;
    if (!topologyOpen) {
      setAngleMeasureActive(false);
      setAngleEdges([]);
      setMapHighlight(EMPTY_MAP_HIGHLIGHT);
      setReviewedClusterId(null);
      if (wasOpen) {
        surfaceBrowseActions.selectFeature({ value: null });
      }
    }
  }, [topologyOpen]);

  const toggleAngleMeasure = useCallback(() => {
    setAngleMeasureActive(active => {
      const next = !active;
      if (!next) setAngleEdges([]);
      else showStatus('依次点击地图上两条相连的边以测量转角');
      return next;
    });
  }, []);

  const clearAngleEdges = useCallback(() => {
    setAngleEdges([]);
  }, []);

  const pickAngleEdge = useCallback((feature: SelectedFeature): boolean => {
    if (!topologyOpen || !angleMeasureActive) return false;
    if (!isNodeFeature(feature)) {
      setAngleEdges(current => {
        if (
          current.length === 1 &&
          current[0].properties.u === feature.properties.u &&
          current[0].properties.v === feature.properties.v &&
          current[0].properties.key === feature.properties.key
        ) {
          return current;
        }
        return current.length === 1 ? [current[0], feature] : [feature];
      });
    } else {
      showStatus('点击两条相连的边以测量转角');
    }
    return true;
  }, [topologyOpen, angleMeasureActive]);

  const clearHighlight = useCallback(() => {
    setMapHighlight(EMPTY_MAP_HIGHLIGHT);
  }, []);

  const resetForCollapse = useCallback(() => {
    setReviewedClusterId(null);
    setMapHighlight(EMPTY_MAP_HIGHLIGHT);
  }, []);

  return {
    angleMeasureActive,
    angleEdges,
    mapHighlight,
    setMapHighlight,
    clearHighlight,
    reviewedClusterId,
    setReviewedClusterId,
    toggleAngleMeasure,
    clearAngleEdges,
    pickAngleEdge,
    resetForCollapse,
  };
}
