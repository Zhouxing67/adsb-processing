import { useMemo } from 'react';
import { useMapLabelStyle } from './useMapLabelStyle';
import { buildPreviewScene } from './previewScene';
import { renderDeckBatch } from './deckSceneRenderer';

export function useMapPreviewLayers({
  selected, highlightOverlays, suppressIncidentHighlight, drawPoints, previewOverlays, state,
}: Parameters<typeof buildPreviewScene>[0]) {
  const { selectionColor } = useMapLabelStyle();
  return useMemo(() => buildPreviewScene({
    selected, highlightOverlays, suppressIncidentHighlight, drawPoints, previewOverlays, state,
  }, selectionColor).map(renderDeckBatch),
  [selected, highlightOverlays, suppressIncidentHighlight, drawPoints, previewOverlays, state, selectionColor]);
}
