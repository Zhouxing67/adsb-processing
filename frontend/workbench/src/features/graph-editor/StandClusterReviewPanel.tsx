import { useMemo } from 'react';
import { ChevronRight, Crosshair, X } from 'lucide-react';
import type { EdgeProperties, GeoFeature, LineGeometry, StandCluster } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ScrollArea } from '@/components/ui/scroll-area';
import { ListItemCard } from '@/components/ui/workbench-shell';
import { formatClusterLabel, formatEdgeId } from '@/domain/features';
import { standClusterColor } from '@/domain/palette';

interface StandClusterReviewPanelProps {
  cluster: StandCluster;
  edges: GeoFeature<LineGeometry, EdgeProperties>[];
  onSelectEdge(edge: GeoFeature<LineGeometry, EdgeProperties>): void;
  onClose(): void;
}

export function StandClusterReviewPanel({
  cluster,
  edges,
  onSelectEdge,
  onClose,
}: StandClusterReviewPanelProps) {
  const clusterColor = standClusterColor(cluster.c_id);

  const sortedEdges = useMemo(
    () =>
      [...edges].sort((left, right) => {
        const leftLabel = left.properties.ref || formatEdgeId(left.properties.id);
        const rightLabel = right.properties.ref || formatEdgeId(right.properties.id);
        return leftLabel.localeCompare(rightLabel, undefined, { numeric: true });
      }),
    [edges],
  );

  return (
    <aside className="details relative flex h-full min-h-0 w-full flex-col bg-background">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-5">
        <div className="flex min-w-0 items-center gap-2">
          <i
            className="h-2.5 w-2.5 shrink-0 rounded-full"
            style={{ background: clusterColor }}
            aria-hidden="true"
          />
          <h2 className="m-0 truncate text-[15px] font-semibold text-foreground" title={formatClusterLabel(cluster)}>
            {formatClusterLabel(cluster)}
          </h2>
          <Badge variant="secondary" className="shrink-0 tabular-nums">
            {sortedEdges.length}
          </Badge>
        </div>
        <Button variant="ghost" size="icon-xs" aria-label="结束机位聚类检查" onClick={onClose}>
          <X className="h-4 w-4" />
        </Button>
      </div>

      <ScrollArea className="min-h-0 flex-1">
        <div className="p-4">
          {sortedEdges.length === 0 ? (
            <p className="m-0 text-xs text-muted-foreground">当前聚类在图上没有匹配的机位边。</p>
          ) : (
            <ul className="m-0 grid list-none gap-1.5 p-0">
              {sortedEdges.map(edge => {
                const edgeId = formatEdgeId(edge.properties.id);
                const label = edge.properties.ref || edgeId;
                return (
                  <ListItemCard
                    key={edgeId}
                    dotColor={clusterColor}
                    actions={<ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />}
                  >
                    <Button
                      variant="ghost"
                      size="xs"
                      className="h-auto min-w-0 flex-1 justify-start gap-1 px-0 py-0 text-left font-normal text-foreground hover:bg-transparent hover:text-primary"
                      title={edgeId}
                      onClick={() => onSelectEdge(edge)}
                    >
                      <span className="truncate">{label}</span>
                      <Crosshair className="h-3 w-3 shrink-0 opacity-0 transition-opacity group-hover:opacity-60" />
                    </Button>
                  </ListItemCard>
                );
              })}
            </ul>
          )}
        </div>
      </ScrollArea>
    </aside>
  );
}
