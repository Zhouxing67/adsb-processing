import { useMapLabelStyle } from './useMapLabelStyle';
import type { Layer } from '@deck.gl/core';
import type { PathStyleExtensionProps } from '@deck.gl/extensions';
import { PathStyleExtension } from '@deck.gl/extensions';
import { TileLayer } from '@deck.gl/geo-layers';
import { BitmapLayer, PathLayer, ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import type { SelectedFeature, SourceEdgeFeature, SourceEdgeFeatureCollection, WorkbenchState } from '@/api/types';
import { formatEdgeId } from '@/domain/features';
import { hexToRgba, type RgbaColor } from '@/domain/palette';
import { useMemo } from 'react';
import type { DeckPickItem } from './deckViewport';
import {
  formatGraphFeatureTooltip,
  partitionAirportGraph,
  resolveEdgeColor,
  resolveEdgeWeight,
  resolveIntermediateNodeColor,
  resolveParkingColor,
  type GraphEdgeFeature,
  type GraphNodeFeature,
  type ParkingEndpointNode,
} from './graphLayers';
import { sourceEdgeStyle, sourceEdgeTooltip } from './sourceEdgeLayer';

const DASH_EXTENSION = new PathStyleExtension({ dash: true });
const EDGE_HOVER_COLOR: RgbaColor = [36, 55, 70, 255];

interface GraphEdgeDatum extends Extract<DeckPickItem, { kind: 'graph-feature' }> {
  path: Array<[number, number]>;
  aeroway: unknown;
  clusterId: number | null;
}

interface GraphNodeDatum extends Extract<DeckPickItem, { kind: 'graph-feature' }> {
  position: [number, number];
  radius: number;
  fillColor: RgbaColor;
}

interface SourceEdgeDatum extends Extract<DeckPickItem, { kind: 'source-edge' }> {
  path: Array<[number, number]>;
  color: RgbaColor;
  width: number;
  dashArray: [number, number];
}

interface UseGraphDeckLayersOptions {
  state: WorkbenchState;
  baseLayer: 'none' | 'osm' | 'satellite';
  showTaxiways: boolean;
  showRunways: boolean;
  showRunwayInterfaces: boolean;
  showSourceEdges: boolean;
  sourceEdges: SourceEdgeFeatureCollection | null;
  sourceEdgesInteractive: boolean;
  selectedSourceEdgeId: string | null;
  showParking: boolean;
  showIntermediateNodes: boolean;
  colorByCluster: boolean;
  hasOverlay: boolean;
  hoveredId: string | null;
}

export interface GraphDeckLayerGroups {
  baseLayers: Layer[];
  lowerSourceLayers: Layer[];
  edgeLayers: Layer[];
  upperSourceLayers: Layer[];
  nodeLayers: Layer[];
}

function toEdgeData(features: GraphEdgeFeature[], prefix: string): GraphEdgeDatum[] {
  const result: GraphEdgeDatum[] = [];
  for (let i = 0; i < features.length; i += 1) {
    const feature = features[i];
    const coords = feature.geometry.coordinates;
    if (coords.length < 2) continue;
    const rawClusterId = feature.properties.cluster_id;
    const edgeKey = feature.properties.id ? formatEdgeId(feature.properties.id) : String(i);
    result.push({
      kind: 'graph-feature',
      feature: feature as SelectedFeature,
      tooltip: formatGraphFeatureTooltip(feature as unknown as GeoJSON.Feature),
      hoverId: `${prefix}:${edgeKey}`,
      path: coords,
      aeroway: feature.properties.aeroway,
      clusterId: typeof rawClusterId === 'number' ? rawClusterId : null,
    });
  }
  return result;
}

function toParkingNodeData(
  nodes: ParkingEndpointNode[],
  colorByCluster: boolean,
  hasOverlay: boolean,
): GraphNodeDatum[] {
  const alpha = hasOverlay ? 115 : 230;
  return nodes.map(({ feature, clusterId }, i) => ({
    kind: 'graph-feature',
    feature: feature as SelectedFeature,
    tooltip: formatGraphFeatureTooltip(feature as unknown as GeoJSON.Feature),
    hoverId: `parking-node:${String(feature.properties.id ?? i)}`,
    position: feature.geometry.coordinates,
    radius: 3.6,
    fillColor: hexToRgba(resolveParkingColor(clusterId, colorByCluster), alpha),
  }));
}

function toIntermediateNodeData(nodes: GraphNodeFeature[]): GraphNodeDatum[] {
  return nodes.map((feature, i) => {
    const p = feature.properties as Record<string, unknown>;
    return {
      kind: 'graph-feature',
      feature: feature as SelectedFeature,
      tooltip: formatGraphFeatureTooltip(feature as unknown as GeoJSON.Feature),
      hoverId: `node:${String(feature.properties.id ?? i)}`,
      position: feature.geometry.coordinates,
      radius: Math.max(Number(p.radius) || 0, 3.2),
      fillColor: hexToRgba(resolveIntermediateNodeColor(p.color), 217),
    };
  });
}

function toRunwayInterfaceNodeData(nodes: GraphNodeFeature[], fillColor: RgbaColor): GraphNodeDatum[] {
  return nodes.map((feature, i) => ({
    kind: 'graph-feature',
    feature: feature as SelectedFeature,
    tooltip: formatGraphFeatureTooltip(feature as unknown as GeoJSON.Feature),
    hoverId: `runway-if:${String(feature.properties.id ?? i)}`,
    position: feature.geometry.coordinates,
    radius: 8,
    fillColor,
  }));
}

function buildEdgePathLayer(
  id: string,
  data: GraphEdgeDatum[],
  colorByCluster: boolean,
  hasOverlay: boolean,
  hoveredId: string | null,
): PathLayer<GraphEdgeDatum> {
  const edgeAlpha = hasOverlay ? 87 : 209;
  return new PathLayer<GraphEdgeDatum>({
    id,
    data,
    getPath: d => d.path,
    getColor: d =>
      hoveredId === d.hoverId
        ? EDGE_HOVER_COLOR
        : hexToRgba(resolveEdgeColor(d.aeroway, d.clusterId, colorByCluster), edgeAlpha),
    getWidth: d =>
      hoveredId === d.hoverId
        ? 5
        : resolveEdgeWeight(d.aeroway, d.clusterId, hasOverlay, colorByCluster),
    widthUnits: 'pixels',
    widthMinPixels: 1.2,
    capRounded: true,
    jointRounded: true,
    pickable: true,
    updateTriggers: {
      getColor: [colorByCluster, hasOverlay, hoveredId],
      getWidth: [colorByCluster, hasOverlay, hoveredId],
    },
  });
}

export function useGraphDeckLayers({
  state,
  baseLayer,
  showTaxiways,
  showRunways,
  showRunwayInterfaces,
  showSourceEdges,
  sourceEdges,
  sourceEdgesInteractive,
  selectedSourceEdgeId,
  showParking,
  showIntermediateNodes,
  colorByCluster,
  hasOverlay,
  hoveredId,
}: UseGraphDeckLayersOptions): GraphDeckLayerGroups {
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

  const partition = useMemo(() => partitionAirportGraph(state), [state]);
  const taxiwayData = useMemo(() => toEdgeData(partition.taxiwayEdges, 'taxiway'), [partition.taxiwayEdges]);
  const runwayData = useMemo(() => toEdgeData(partition.runwayEdges, 'runway'), [partition.runwayEdges]);
  const parkingData = useMemo(() => toEdgeData(partition.parkingEdges, 'parking'), [partition.parkingEdges]);
  const warningColor = labelStyle.warningColor;
  const runwayInterfaceData = useMemo(
    () => toRunwayInterfaceNodeData(partition.runwayInterfaceNodes, [warningColor[0], warningColor[1], warningColor[2], 230]),
    [partition.runwayInterfaceNodes, warningColor],
  );
  const intermediateNodeData = useMemo(
    () => toIntermediateNodeData(partition.intermediateNodes),
    [partition.intermediateNodes],
  );
  const parkingNodeData = useMemo(
    () => toParkingNodeData(partition.parkingEndpointNodes, colorByCluster, hasOverlay),
    [partition.parkingEndpointNodes, colorByCluster, hasOverlay],
  );

  const sourceEdgeData = useMemo<SourceEdgeDatum[]>(() => {
    if (!showSourceEdges || !sourceEdges?.features.length) return [];
    const result: SourceEdgeDatum[] = [];
    for (const feature of sourceEdges.features) {
      const coords = feature.geometry.coordinates;
      if (coords.length < 2) continue;
      const style = sourceEdgeStyle(feature as SourceEdgeFeature, selectedSourceEdgeId);
      result.push({
        kind: 'source-edge',
        feature,
        tooltip: sourceEdgeTooltip(feature),
        hoverId: `source:${feature.properties.source_id}`,
        path: coords,
        color: hexToRgba(style.color, Math.round(style.opacity * 255)),
        width: style.weight,
        dashArray: style.dashArray,
      });
    }
    return result;
  }, [showSourceEdges, sourceEdges, selectedSourceEdgeId]);

  const sourceLayers = useMemo<Layer[]>(() => {
    if (sourceEdgeData.length === 0) return [];
    return [
      new PathLayer<SourceEdgeDatum, PathStyleExtensionProps<SourceEdgeDatum>>({
        id: 'airport-source-edges',
        data: sourceEdgeData,
        getPath: d => d.path,
        getColor: d => (hoveredId === d.hoverId ? [d.color[0], d.color[1], d.color[2], 255] : d.color),
        getWidth: d => (hoveredId === d.hoverId ? 5 : d.width),
        getDashArray: d => {
          const w = hoveredId === d.hoverId ? 5 : d.width;
          return [d.dashArray[0] / w, d.dashArray[1] / w];
        },
        dashJustified: true,
        extensions: [DASH_EXTENSION],
        widthUnits: 'pixels',
        widthMinPixels: 1.5,
        capRounded: true,
        jointRounded: true,
        pickable: sourceEdgesInteractive,
        updateTriggers: {
          getColor: [hoveredId],
          getWidth: [hoveredId],
          getDashArray: [hoveredId],
        },
      }),
    ];
  }, [sourceEdgeData, sourceEdgesInteractive, hoveredId]);

  const edgeLayers = useMemo<Layer[]>(() => {
    const layers: Layer[] = [];
    if (showTaxiways && taxiwayData.length > 0) {
      layers.push(buildEdgePathLayer('airport-taxiways', taxiwayData, colorByCluster, hasOverlay, hoveredId));
    }
    if (showRunways && runwayData.length > 0) {
      layers.push(buildEdgePathLayer('airport-runways', runwayData, colorByCluster, hasOverlay, hoveredId));
    }
    if (showParking && parkingData.length > 0) {
      layers.push(buildEdgePathLayer('airport-parking', parkingData, colorByCluster, hasOverlay, hoveredId));
    }
    return layers;
  }, [showTaxiways, showRunways, showParking, taxiwayData, runwayData, parkingData, colorByCluster, hasOverlay, hoveredId]);

  const nodeLayers = useMemo<Layer[]>(() => {
    const layers: Layer[] = [];
    if (showParking && parkingNodeData.length > 0) {
      layers.push(
        new ScatterplotLayer<GraphNodeDatum>({
          id: 'airport-parking-nodes',
          data: parkingNodeData,
          getPosition: d => d.position,
          getFillColor: d => d.fillColor,
          getRadius: d => d.radius,
          radiusUnits: 'pixels',
          stroked: true,
          getLineColor: [255, 255, 255, 255],
          lineWidthUnits: 'pixels',
          getLineWidth: 1,
          pickable: true,
        }),
      );
    }
    if (showIntermediateNodes && intermediateNodeData.length > 0) {
      layers.push(
        new ScatterplotLayer<GraphNodeDatum>({
          id: 'airport-intermediate-nodes',
          data: intermediateNodeData,
          getPosition: d => d.position,
          getFillColor: d => d.fillColor,
          getRadius: d => d.radius,
          radiusUnits: 'pixels',
          stroked: true,
          getLineColor: [255, 255, 255, 255],
          lineWidthUnits: 'pixels',
          getLineWidth: 1,
          pickable: true,
        }),
      );
    }
    if (showRunwayInterfaces && runwayInterfaceData.length > 0) {
      layers.push(
        new ScatterplotLayer<GraphNodeDatum>({
          id: 'airport-runway-interfaces',
          data: runwayInterfaceData,
          getPosition: d => d.position,
          getFillColor: d => d.fillColor,
          getRadius: d => d.radius,
          radiusUnits: 'pixels',
          stroked: true,
          getLineColor: [255, 255, 255, 255],
          lineWidthUnits: 'pixels',
          getLineWidth: 1.5,
          pickable: true,
        }),
        new TextLayer<GraphNodeDatum>({
          id: 'airport-runway-interface-labels',
          data: runwayInterfaceData,
          getPosition: d => d.position,
          getText: () => 'R',
          getColor: [255, 255, 255, 255],
          getSize: labelStyle.badgeSize,
          sizeUnits: 'pixels',
          fontWeight: 700,
          fontFamily: labelStyle.uiFont,
          getTextAnchor: 'middle',
          getAlignmentBaseline: 'center',
          pickable: false,
        }),
      );
    }
    return layers;
  }, [
    labelStyle,
    showParking,
    showIntermediateNodes,
    showRunwayInterfaces,
    parkingNodeData,
    intermediateNodeData,
    runwayInterfaceData,
  ]);

  return {
    baseLayers,
    lowerSourceLayers: sourceEdgesInteractive ? [] : sourceLayers,
    edgeLayers,
    upperSourceLayers: sourceEdgesInteractive ? sourceLayers : [],
    nodeLayers,
  };
}
