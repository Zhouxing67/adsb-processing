import type { components as Api } from '../../api/generated/workbench';
import type { EdgeIdentity, GeoFeature, LineGeometry, NodeId } from '../../api/types';

export type CollapsePreview = Api['schemas']['CollapseNodesPreviewResponse'];
export type TopologyDiagnostics = Api['schemas']['TopologyDiagnosticsResponse'];
export type SharpTurnIssue = Api['schemas']['SharpTurnIssueResponse'];
export type ComplexJunctionCluster = Api['schemas']['ComplexJunctionClusterResponse'];
export type EdgeDeletePreview = Api['schemas']['DeleteEdgePreviewResponse'];
export type NodeDeletePreview = Api['schemas']['DeleteNodePreviewResponse'];
export type SplitPreview = Api['schemas']['SplitSourcePreviewResponse'];

export type GraphDialogState =
  | { kind: 'collapse'; preview: CollapsePreview }
  | { kind: 'delete-edge'; preview: EdgeDeletePreview; edge: EdgeIdentity }
  | { kind: 'delete-node'; preview: NodeDeletePreview; node: NodeId }
  | { kind: 'split'; preview: SplitPreview; edge: EdgeIdentity; longitude: number; latitude: number };

export type PreviewGeometry = GeoFeature<LineGeometry> | null;
