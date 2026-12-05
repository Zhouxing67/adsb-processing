import type { WorkbenchState } from '../../api/types';
import { formatEdgeId } from '../../domain/features';
import {
  AEROWAY_EDGE_COLORS,
  INTERMEDIATE_NODE_COLOR,
  standClusterColor,
  UNCLUSTERED_STAND_COLOR,
} from '../../domain/palette';
import { escapeHtml } from './mapFormatting';

export function formatGraphFeatureTooltip(feature: GeoJSON.Feature): string {
  const properties = feature.properties ?? {};
  const node = feature.geometry.type === 'Point';
  const identity = node ? properties.id : formatEdgeId(properties.id);
  const details = [
    properties.aeroway,
    properties.ref,
    properties.name,
    properties.cluster_id != null ? `类别 #${properties.cluster_id}` : null,
  ].filter(value => value !== null && value !== undefined && value !== '');
  const suffix = details.length ? ` · ${details.map(escapeHtml).join(' / ')}` : '';
  return `<strong>${node ? '节点' : '边'} ${escapeHtml(identity)}</strong>${suffix}`;
}

export type GraphEdgeFeature = WorkbenchState['edges']['features'][number];
export type GraphNodeFeature = WorkbenchState['nodes']['features'][number];

export interface ParkingEndpointNode {
  feature: GraphNodeFeature;
  clusterId: number | null;
}

export interface AirportGraphPartition {
  taxiwayEdges: GraphEdgeFeature[];
  runwayEdges: GraphEdgeFeature[];
  parkingEdges: GraphEdgeFeature[];
  runwayInterfaceNodes: GraphNodeFeature[];
  parkingEndpointNodes: ParkingEndpointNode[];
  intermediateNodes: GraphNodeFeature[];
}

export function resolveParkingColor(clusterId: number | null, clusterMode: boolean): string {
  if (!clusterMode) return AEROWAY_EDGE_COLORS.parking_position;
  return clusterId !== null ? standClusterColor(clusterId) : UNCLUSTERED_STAND_COLOR;
}

export function resolveEdgeColor(
  aeroway: unknown,
  clusterId: number | null,
  clusterMode: boolean,
): string {
  if (aeroway === 'parking_position') {
    return resolveParkingColor(clusterId, clusterMode);
  }
  if (aeroway === 'runway') return AEROWAY_EDGE_COLORS.runway;
  return AEROWAY_EDGE_COLORS.taxiway;
}

export function resolveEdgeWeight(
  aeroway: unknown,
  clusterId: number | null,
  dimmed: boolean,
  clusterMode: boolean,
): number {
  if (dimmed) return aeroway === 'parking_position' ? 2.2 : 1.9;
  if (aeroway === 'runway') return 4.2;
  if (aeroway === 'parking_position') return clusterMode && clusterId !== null ? 3.8 : 3.2;
  return 2.8;
}

export function partitionAirportGraph(
  state: Pick<WorkbenchState, 'nodes' | 'edges'>,
): AirportGraphPartition {
  const taxiwayEdges: GraphEdgeFeature[] = [];
  const runwayEdges: GraphEdgeFeature[] = [];
  const parkingEdges: GraphEdgeFeature[] = [];
  const parkingClusterByNodeId = new Map<string, number | null>();

  for (const edge of state.edges.features) {
    const aeroway = edge.properties.aeroway;
    if (aeroway === 'runway') {
      runwayEdges.push(edge);
    } else if (aeroway === 'parking_position') {
      parkingEdges.push(edge);
      const rawClusterId = edge.properties.cluster_id;
      const clusterId = typeof rawClusterId === 'number' ? rawClusterId : null;
      const uKey = String(edge.properties.u);
      const vKey = String(edge.properties.v);
      if (!parkingClusterByNodeId.has(uKey) || parkingClusterByNodeId.get(uKey) === null) {
        parkingClusterByNodeId.set(uKey, clusterId);
      }
      if (!parkingClusterByNodeId.has(vKey) || parkingClusterByNodeId.get(vKey) === null) {
        parkingClusterByNodeId.set(vKey, clusterId);
      }
    } else {
      taxiwayEdges.push(edge);
    }
  }

  const runwayInterfaceNodes: GraphNodeFeature[] = [];
  const parkingEndpointNodes: ParkingEndpointNode[] = [];
  const intermediateNodes: GraphNodeFeature[] = [];

  for (const node of state.nodes.features) {
    if (node.properties.node_type === 'runway_interface') {
      runwayInterfaceNodes.push(node);
      continue;
    }
    const nodeKey = String(node.properties.id);
    if (node.properties.degree === 1 && parkingClusterByNodeId.has(nodeKey)) {
      parkingEndpointNodes.push({
        feature: node,
        clusterId: parkingClusterByNodeId.get(nodeKey) ?? null,
      });
      continue;
    }
    intermediateNodes.push(node);
  }

  return {
    taxiwayEdges,
    runwayEdges,
    parkingEdges,
    runwayInterfaceNodes,
    parkingEndpointNodes,
    intermediateNodes,
  };
}

export function resolveIntermediateNodeColor(color: unknown): string {
  return String(color || INTERMEDIATE_NODE_COLOR);
}
