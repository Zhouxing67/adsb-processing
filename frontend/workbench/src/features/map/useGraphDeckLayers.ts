import { useMemo } from 'react';
import type { Layer } from '@deck.gl/core';
import { TileLayer } from '@deck.gl/geo-layers';
import { BitmapLayer } from '@deck.gl/layers';
import { useMapLabelStyle } from './useMapLabelStyle';
import { buildEdgeScene, buildNodeScene, buildSourceData, buildSourceScene, prepareAirportScene } from './graphScene';
import { renderDeckBatch } from './deckSceneRenderer';
import { hasTraffic, showStands, type MapSceneInput } from './sceneInput';
import type { MapViewProps } from './types';

export function useGraphDeckLayers(input: MapSceneInput, baseLayer: MapViewProps['baseLayer'] = 'none',
  hoveredId: string | null = null) {
  const labelStyle = useMapLabelStyle();
  const baseLayers = useMemo<Layer[]>(() => {
    if (baseLayer === 'none') return [];
    const tileUrl =
      baseLayer === 'osm'
        ? 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
        : 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
    return [
      new TileLayer({
        id: `base-tiles-${baseLayer}`,
        data: tileUrl,
        minZoom: 0,
        maxZoom: 19,
        tileSize: 256,
        renderSubLayers: props => {
          const { boundingBox } = props.tile;
          return new BitmapLayer(props, {
            data: undefined,
            image: props.data,
            bounds: [boundingBox[0][0], boundingBox[0][1], boundingBox[1][0], boundingBox[1][1]],
          });
        },
      }),
    ];
  }, [baseLayer]);

  const { state, sourceEdges, selectedSourceEdgeId, sourceEdgesInteractive = false, colorByCluster } = input;
  const { taxiways, runways, runwayInterfaces, runwayLabels, parking, clusterLabels, intermediateNodes, sourceEdges: enabled } = input.visibility;
  const visibility = useMemo(() => ({
    taxiways, runways, runwayInterfaces, runwayLabels, parking, clusterLabels, intermediateNodes, sourceEdges: enabled,
  }), [taxiways, runways, runwayInterfaces, runwayLabels, parking, clusterLabels, intermediateNodes, enabled]);
  const dim = hasTraffic(input);
  const prepared = useMemo(() => prepareAirportScene(state), [state]);
  const sourceData = useMemo(() => buildSourceData(enabled, sourceEdges, selectedSourceEdgeId),
    [enabled, sourceEdges, selectedSourceEdgeId]);
  const sources = useMemo(() => buildSourceScene(sourceData, sourceEdgesInteractive, hoveredId).map(renderDeckBatch),
    [sourceData, sourceEdgesInteractive, hoveredId]);
  const edges = useMemo(() => buildEdgeScene(prepared, visibility, colorByCluster, dim, hoveredId).map(renderDeckBatch),
    [prepared, visibility, colorByCluster, dim, hoveredId]);
  const nodes = useMemo(() => buildNodeScene(prepared, visibility, colorByCluster, dim, labelStyle).map(renderDeckBatch),
    [prepared, visibility, colorByCluster, dim, labelStyle]);
  const visible = showStands(input.visibility);
  const stands = useMemo(() => visible ? prepared.stands : [], [prepared, visible]);
  return { baseLayers, sources, edges, nodes, stands };
}
