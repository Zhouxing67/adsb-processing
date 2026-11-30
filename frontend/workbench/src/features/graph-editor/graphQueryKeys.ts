export const graphQueryKeys = {
  all: ['graph'] as const,
  sourceEdges: (revision: number) => [...graphQueryKeys.all, 'source-edges', revision] as const,
};
