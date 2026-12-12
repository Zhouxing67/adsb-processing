import type { EdgeFeatureLike } from './edgeGeometryIndex';

type PointFeature = { geometry: { type: 'Point' } };
type LineFeature = { geometry: { type: 'LineString' }; properties: { aeroway?: string | null } };
type EdgeIdentity = EdgeFeatureLike['properties'];
type StandCluster = {
  c_id: number;
  name?: string | null;
  stands: EdgeIdentity[];
  stand_refs: string[];
};

export function isNodeFeature<T extends PointFeature | LineFeature>(
  feature: T,
): feature is Extract<T, PointFeature> {
  return feature.geometry.type === 'Point';
}

export function isParkingEdgeFeature<T extends PointFeature | LineFeature>(
  feature: T,
): feature is Extract<T, LineFeature> {
  return !isNodeFeature(feature) && 'properties' in feature && feature.properties.aeroway === 'parking_position';
}

export function formatEdgeId(id: Pick<EdgeIdentity, 'u' | 'v' | 'key'>): string {
  return `${id.u}—${id.v}[${id.key}]`;
}

export function formatClusterLabel(cluster: Pick<StandCluster, 'c_id' | 'name'>): string {
  return cluster.name ? `${cluster.name} (#${cluster.c_id})` : `#${cluster.c_id}`;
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

export function matchClusterEdges<T extends { properties: EdgeIdentity }>(
  edges: readonly T[],
  cluster: Pick<StandCluster, 'stands'>,
): T[] {
  if (cluster.stands.length === 0) return [];
  const standKeys = new Set(cluster.stands.map(edgeCanonicalKey));
  return edges.filter(edge => standKeys.has(edgeCanonicalKey(edge.properties)));
}

const UNMATCHED_CLUSTER_STAND_SENTINEL = '__unmatched_cluster__';

/** Merge selected stand filters with stands belonging to selected clusters. */
export function resolveEffectiveStands(
  stands: readonly string[],
  clusterIds: readonly number[],
  standClusters: readonly Pick<StandCluster, 'c_id' | 'stand_refs'>[],
): string[] {
  if (clusterIds.length === 0) return [...stands];
  const selectedClusters = new Set(clusterIds);
  const clusterStandRefs = standClusters
    .filter(cluster => selectedClusters.has(cluster.c_id))
    .flatMap(cluster => cluster.stand_refs);
  const combined = [...new Set([...stands, ...clusterStandRefs])];
  return combined.length > 0 ? combined : [UNMATCHED_CLUSTER_STAND_SENTINEL];
}

export function formatFlightLabel(flight: { flight_number?: unknown; flight_id: string }): string {
  return String(flight.flight_number || flight.flight_id);
}
