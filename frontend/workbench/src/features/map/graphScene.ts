import { circleBatch, pathBatch, polygonBatch, textBatch, type SceneBatch } from './sceneBatch';
import type { SceneStyle } from './sceneStyle';
import type { MapSceneInput } from './sceneInput';
import type { SelectedFeature, SourceEdgeFeature, SourceEdgeFeatureCollection, WorkbenchState } from '@/api/types';
import { formatClusterLabel, formatEdgeId } from '@/domain/features';
import { AEROWAY_EDGE_COLORS, hexToRgba, standClusterColor, type RgbaColor } from '@/domain/palette';
import type { DeckPickItem } from './deckViewport';
import {
  collectRunwayThresholdLabels,
  formatGraphFeatureTooltip,
  collectStandLabels,
  partitionAirportGraph,
  resolveEdgeColor,
  resolveEdgeWeight,
  resolveIntermediateNodeColor,
  resolveParkingColor,
  type GraphEdgeFeature,
  type GraphNodeFeature,
  type ParkingEndpointNode,
  type RunwayThresholdLabelPoint,
} from './graphLayers';
import { sourceEdgeStyle, sourceEdgeTooltip } from './sourceEdgeLayer';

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

interface ClusterOutlineDatum {
  cId: number;
  polygon: Array<[number, number]>;
  color: string;
}

interface ClusterLabelDatum {
  cId: number;
  label: string;
  position: [number, number];
}

function toEdgeData(
  features: GraphEdgeFeature[],
  prefix: string,
  clusterLabelById: ReadonlyMap<number, string>,
): GraphEdgeDatum[] {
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
      tooltip: feature.properties.id
        ? formatGraphFeatureTooltip(feature as unknown as GeoJSON.Feature, clusterLabelById)
        : edgeKey,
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
): SceneBatch {
  const edgeAlpha = hasOverlay ? 87 : 209;
  return pathBatch<GraphEdgeDatum>({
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
    widthMinPixels: 1.2,
    pickable: true,
    updateTriggers: {
      getColor: [colorByCluster, hasOverlay, hoveredId],
      getWidth: [colorByCluster, hasOverlay, hoveredId],
    },
  });
}

export function prepareAirportScene(state: WorkbenchState) {
  const partition = partitionAirportGraph(state);
  const standClusters = state.stand_clusters ?? [];
  const clusterLabelById = new Map<number, string>();
  const clusterOutlines: ClusterOutlineDatum[] = [];
  const clusterLabels: ClusterLabelDatum[] = [];
  for (const cluster of standClusters) {
    const label = formatClusterLabel(cluster);
    clusterLabelById.set(cluster.c_id, label);
    const color = standClusterColor(cluster.c_id);
    for (const ring of cluster.outlines ?? []) {
      if (ring.length >= 4) {
        clusterOutlines.push({ cId: cluster.c_id, polygon: ring, color });
      }
    }
    if (cluster.label_position) {
      clusterLabels.push({ cId: cluster.c_id, label, position: cluster.label_position });
    }
  }
  return {
    partition,
    clusterOutlines,
    clusterLabels,
    taxiwayData: toEdgeData(partition.taxiwayEdges, 'taxiway', clusterLabelById),
    runwayData: toEdgeData(partition.runwayEdges, 'runway', clusterLabelById),
    parkingData: toEdgeData(partition.parkingEdges, 'parking', clusterLabelById),
    runwayLabelData: collectRunwayThresholdLabels(partition.runwayEdges),
    intermediateNodeData: toIntermediateNodeData(partition.intermediateNodes),
    stands: collectStandLabels(partition.parkingEdges, state.nodes.features),
  };
}

type Prepared = ReturnType<typeof prepareAirportScene>;

export function buildSourceData(showSourceEdges: boolean, sourceEdges: SourceEdgeFeatureCollection | null,
  selectedSourceEdgeId: string | null = null) {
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
}

export function buildSourceScene(sourceEdgeData: SourceEdgeDatum[], sourceEdgesInteractive: boolean, hoveredId: string | null) {
  if (sourceEdgeData.length === 0) return [];
  return [
    pathBatch<SourceEdgeDatum>({
      id: 'airport-source-edges',
      data: sourceEdgeData,
      getPath: d => d.path,
      getColor: d => (hoveredId === d.hoverId ? [d.color[0], d.color[1], d.color[2], 255] : d.color),
      getWidth: d => (hoveredId === d.hoverId ? 5 : d.width),
      getDashUnits: d => {
        const w = hoveredId === d.hoverId ? 5 : d.width;
        return [d.dashArray[0] / w, d.dashArray[1] / w];
      },
      widthMinPixels: 1.5,
      pickable: sourceEdgesInteractive,
      updateTriggers: {
        getColor: [hoveredId],
        getWidth: [hoveredId],
        getDashArray: [hoveredId],
      },
    }),
  ];
}

export function buildEdgeScene({ taxiwayData, runwayData, parkingData, clusterOutlines }: Prepared,
  { taxiways: showTaxiways, runways: showRunways, parking: showParking }: MapSceneInput['visibility'],
  colorByCluster: boolean, hasOverlay: boolean, hoveredId: string | null) {
  const layers: SceneBatch[] = [];
  if (showParking && colorByCluster && clusterOutlines.length > 0) {
    const fillAlpha = hasOverlay ? 14 : 26;
    const strokeAlpha = hasOverlay ? 95 : 195;
    layers.push(
      polygonBatch<ClusterOutlineDatum>({
        id: 'airport-cluster-fills',
        data: clusterOutlines,
        getPolygon: d => d.polygon,
        getFillColor: d => hexToRgba(d.color, fillAlpha),
        pickable: false,
        updateTriggers: { getFillColor: [hasOverlay] },
      }),
      pathBatch<ClusterOutlineDatum>({
        id: 'airport-cluster-outlines',
        data: clusterOutlines,
        getPath: d => d.polygon,
        getColor: d => hexToRgba(d.color, strokeAlpha),
        getWidth: 1.6,
        getDashUnits: [6, 4],
        widthMinPixels: 1.2,
        pickable: false,
        updateTriggers: { getColor: [hasOverlay] },
      }),
    );
  }
  if (showTaxiways && taxiwayData.length > 0) {
    layers.push(buildEdgePathLayer('airport-taxiways', taxiwayData, false, hasOverlay, hoveredId));
  }
  if (showRunways && runwayData.length > 0) {
    layers.push(buildEdgePathLayer('airport-runways', runwayData, false, hasOverlay, hoveredId));
  }
  if (showParking && parkingData.length > 0) {
    layers.push(buildEdgePathLayer('airport-parking', parkingData, false, hasOverlay, hoveredId));
  }
  return layers;
}

export function buildNodeScene({ partition, intermediateNodeData, runwayLabelData, clusterLabels }: Prepared,
  { parking: showParking, intermediateNodes: showIntermediateNodes, runwayInterfaces: showRunwayInterfaces,
    runways: showRunways, runwayLabels: showRunwayLabels, clusterLabels: showClusterLabels }: MapSceneInput['visibility'],
  colorByCluster: boolean, hasOverlay: boolean, labelStyle: SceneStyle) {
  const [r, g, b] = labelStyle.warningColor;
  const runwayInterfaceData = showRunwayInterfaces
    ? toRunwayInterfaceNodeData(partition.runwayInterfaceNodes, [r, g, b, 230]) : [];
  const parkingNodeData = showParking ? toParkingNodeData(partition.parkingEndpointNodes, false, hasOverlay) : [];
  const layers: SceneBatch[] = [];
  if (showParking && parkingNodeData.length > 0) {
    layers.push(
      circleBatch<GraphNodeDatum>({
        id: 'airport-parking-nodes',
        data: parkingNodeData,
        getPosition: d => d.position,
        getFillColor: d => d.fillColor,
        getRadius: d => d.radius,
        getLineColor: [255, 255, 255, 255],
        getLineWidth: 1,
        pickable: true,
      }),
    );
  }
  if (showIntermediateNodes && intermediateNodeData.length > 0) {
    layers.push(
      circleBatch<GraphNodeDatum>({
        id: 'airport-intermediate-nodes',
        data: intermediateNodeData,
        getPosition: d => d.position,
        getFillColor: d => d.fillColor,
        getRadius: d => d.radius,
        getLineColor: [255, 255, 255, 255],
        getLineWidth: 1,
        pickable: true,
      }),
    );
  }
  if (showRunwayInterfaces && runwayInterfaceData.length > 0) {
    layers.push(
      circleBatch<GraphNodeDatum>({
        id: 'airport-runway-interfaces',
        data: runwayInterfaceData,
        getPosition: d => d.position,
        getFillColor: d => d.fillColor,
        getRadius: d => d.radius,
        getLineColor: [255, 255, 255, 255],
        getLineWidth: 1.5,
        pickable: true,
      }),
      textBatch<GraphNodeDatum>({
        id: 'airport-runway-interface-labels',
        data: runwayInterfaceData,
        getPosition: d => d.position,
        getText: () => 'R',
        getColor: [255, 255, 255, 255],
        getSize: labelStyle.badgeSize,
        fontWeight: 700,
        fontFamily: labelStyle.uiFont,
        pickable: false,
      }),
    );
  }
  if (showRunways && showRunwayLabels && runwayLabelData.length > 0) {
    layers.push(
      textBatch<RunwayThresholdLabelPoint>({
        id: 'airport-runway-threshold-labels',
        data: runwayLabelData,
        getPosition: d => [d.lng, d.lat],
        getText: d => d.label,
        getPixelOffset: d => [d.outwardX * 14, d.outwardY * 14],
        getColor: [255, 255, 255, 255],
        getBackgroundColor: hexToRgba(AEROWAY_EDGE_COLORS.runway, 235),
        getBorderColor: [255, 255, 255, 255],
        getBorderWidth: 1.5,
        backgroundPadding: [5, 2],
        getSize: labelStyle.badgeSize,
        fontWeight: 700,
        fontFamily: labelStyle.numberFont,
        pickable: false,
      }),
    );
  }
  if (showParking && colorByCluster && showClusterLabels && clusterLabels.length > 0) {
    layers.push(
      textBatch<ClusterLabelDatum>({
        id: 'airport-cluster-labels',
        data: clusterLabels,
        getPosition: d => d.position,
        getText: d => d.label,
        getColor: hexToRgba(labelStyle.stand.text, hasOverlay ? 180 : 245),
        getBackgroundColor: [255, 255, 255, hasOverlay ? 185 : 230],
        getBorderColor: [148, 163, 184, hasOverlay ? 140 : 210],
        getBorderWidth: 1,
        backgroundPadding: [5, 2],
        getSize: labelStyle.badgeSize,
        fontWeight: 600,
        fontFamily: labelStyle.uiFont,
        pickable: false,
      }),
    );
  }
  return layers;
}
