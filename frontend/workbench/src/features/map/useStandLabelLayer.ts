import type { Layer } from '@deck.gl/core';
import { TextLayer } from '@deck.gl/layers';
import type { WorkbenchState } from '@/api/types';
import { useMemo } from 'react';
import { collectStandLabels, partitionAirportGraph, type StandLabelPoint } from './graphLayers';

interface UseStandLabelLayerOptions {
  state: WorkbenchState;
  visible: boolean;
  deckZoom: number;
}

function resolveStandLabelFontSize(leafletZoom: number): number {
  const scaled = 6 + (leafletZoom - 13) * 1.4;
  return Math.round(Math.min(15, Math.max(5.5, scaled)) * 10) / 10;
}

export function useStandLabelLayer({
  state,
  visible,
  deckZoom,
}: UseStandLabelLayerOptions): Layer | null {
  const labels = useMemo(
    () => collectStandLabels(partitionAirportGraph(state).parkingEdges, state.nodes.features),
    [state],
  );
  const fontSize = resolveStandLabelFontSize(deckZoom + 1);

  return useMemo(() => {
    if (!visible || labels.length === 0) return null;
    return new TextLayer<StandLabelPoint>({
      id: 'airport-stand-labels',
      data: labels,
      getPosition: d => [d.lng, d.lat],
      getText: d => d.ref,
      getColor: [15, 23, 42, 240],
      getSize: fontSize,
      sizeUnits: 'pixels',
      getAngle: d => -d.angleDeg,
      getTextAnchor: d => (d.placement === 'tip-right' ? 'start' : d.placement === 'tip-left' ? 'end' : 'middle'),
      getAlignmentBaseline: 'center',
      getPixelOffset: d =>
        d.placement === 'tip-right' ? [6, 0] : d.placement === 'tip-left' ? [-6, 0] : [0, 0],
      fontFamily: '"Segoe UI", "Microsoft YaHei", system-ui, -apple-system, sans-serif',
      fontWeight: 600,
      outlineWidth: 3,
      outlineColor: [255, 255, 255, 235],
      fontSettings: { sdf: true },
      characterSet: 'auto',
      pickable: false,
      updateTriggers: {
        getSize: [fontSize],
      },
    });
  }, [visible, labels, fontSize]);
}
