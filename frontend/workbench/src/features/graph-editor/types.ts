import type { components as GraphApi } from '../../api/generated/graph';
import type { EdgeIdentity, GeoFeature, LineGeometry, NodeId } from '../../api/types';

export type CollapsePreview = GraphApi['schemas']['CollapseNodesPreviewResponse'];
export type TopologyDiagnostics = GraphApi['schemas']['TopologyDiagnosticsResponse'];
export type SharpTurnIssue = GraphApi['schemas']['SharpTurnIssueResponse'];
export type ComplexJunctionCluster = GraphApi['schemas']['ComplexJunctionClusterResponse'];
export type EdgeDeletePreview = GraphApi['schemas']['DeleteEdgePreviewResponse'];
export type NodeDeletePreview = GraphApi['schemas']['DeleteNodePreviewResponse'];
export type SplitPreview = GraphApi['schemas']['SplitSourcePreviewResponse'];

export type GraphDialogState =
  | { kind: 'collapse'; preview: CollapsePreview }
  | { kind: 'delete-edge'; preview: EdgeDeletePreview; edge: EdgeIdentity }
  | { kind: 'delete-node'; preview: NodeDeletePreview; node: NodeId }
  | { kind: 'split'; preview: SplitPreview; edge: EdgeIdentity; longitude: number; latitude: number };

export type PreviewGeometry = GeoFeature<LineGeometry> | null;
