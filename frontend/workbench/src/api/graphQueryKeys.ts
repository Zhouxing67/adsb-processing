export const graphQueryKeys = {
  all: ['graph'] as const,
  sourceEdges: (revision: number) => [...graphQueryKeys.all, 'source-edges', revision] as const,
  topologyDiagnostics: (revision: number, maxTurnAngleDeg = 130, shortEdgeM = 60) =>
    [...graphQueryKeys.all, 'topology-diagnostics', revision, maxTurnAngleDeg, shortEdgeM] as const,
};
