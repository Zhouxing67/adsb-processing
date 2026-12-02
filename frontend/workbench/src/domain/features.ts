import type {
  EdgeIdentity,
  EdgeProperties,
  GeoFeature,
  LineGeometry,
  NodeProperties,
  PointGeometry,
  SelectedFeature,
  StandCluster,
} from '@/api/types';

export function isNodeFeature(
  feature: SelectedFeature,
): feature is GeoFeature<PointGeometry, NodeProperties> {
  return feature.geometry.type === 'Point';
}

export function isParkingEdgeFeature(
  feature: SelectedFeature,
): feature is GeoFeature<LineGeometry, EdgeProperties> {
  return !isNodeFeature(feature) && feature.properties.aeroway === 'parking_position';
}

export function formatEdgeId(id: Pick<EdgeIdentity, 'u' | 'v' | 'key'>): string {
  return `${id.u}—${id.v} · ${id.key}`;
}

export function formatClusterLabel(cluster: Pick<StandCluster, 'c_id' | 'name'>): string {
  return cluster.name ? `#${cluster.c_id} · ${cluster.name}` : `#${cluster.c_id}`;
}

export function formatRouteOd(route: {
  movement: string;
  stand_ref: string;
  runway_ref: string;
}): string {
  return route.movement === 'departure'
    ? `${route.stand_ref} → ${route.runway_ref}`
    : `${route.runway_ref} → ${route.stand_ref}`;
}

export function isSameEdge(
  left: Pick<EdgeIdentity, 'u' | 'v' | 'key'>,
  right: Pick<EdgeIdentity, 'u' | 'v' | 'key'>,
): boolean {
  return (
    left.key === right.key &&
    ((left.u === right.u && left.v === right.v) || (left.u === right.v && left.v === right.u))
  );
}

export function edgeCanonicalKey(edge: Pick<EdgeIdentity, 'u' | 'v' | 'key'>): string {
  const [a, b] = edge.u <= edge.v ? [edge.u, edge.v] : [edge.v, edge.u];
  return `${a}\0${b}\0${edge.key}`;
}

export function matchClusterEdges(
  edges: GeoFeature<LineGeometry, EdgeProperties>[],
  cluster: Pick<StandCluster, 'stands'>,
): GeoFeature<LineGeometry, EdgeProperties>[] {
  if (cluster.stands.length === 0) return [];
  const standKeys = new Set(cluster.stands.map(edgeCanonicalKey));
  return edges.filter(edge => standKeys.has(edgeCanonicalKey(edge.properties)));
}
