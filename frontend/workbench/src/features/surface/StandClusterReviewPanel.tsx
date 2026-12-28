import { useMemo, useState } from 'react';
import { CaretRight as ChevronRight, Crosshair, MagnifyingGlass as Search } from '@phosphor-icons/react';
import type { EdgeProperties, GeoFeature, LineGeometry, StandCluster } from '@/api/types';
import { MetricGrid, PanelSection } from '@/components/ui/control-layout';
import { Card } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { Input } from '@/components/ui/input';
import { InspectorPanel } from '@/components/ui/inspector-panel';
import { ScrollArea } from '@/components/ui/scroll-area';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { formatClusterLabel, formatEdgeId } from '@/domain/features';
import { standClusterColor } from '@/domain/palette';

const SOURCE_LABELS: Record<string, string> = {
  osm: 'OSM',
  manual: '手动',
  derived: '派生',
};

interface StandClusterReviewPanelProps {
  cluster: StandCluster;
  edges: GeoFeature<LineGeometry, EdgeProperties>[];
  onSelectEdge(edge: GeoFeature<LineGeometry, EdgeProperties>): void;
  onFocusEdge?(edge: GeoFeature<LineGeometry, EdgeProperties>): void;
  onClose(): void;
}

export function StandClusterReviewPanel({
  cluster,
  edges,
  onSelectEdge,
  onFocusEdge,
  onClose,
}: StandClusterReviewPanelProps) {
  const clusterColor = standClusterColor(cluster.c_id);
  const [query, setQuery] = useState('');

  const sortedEdges = useMemo(
    () =>
      [...edges].sort((left, right) => {
        const leftLabel = left.properties.ref || formatEdgeId(left.properties.id);
        const rightLabel = right.properties.ref || formatEdgeId(right.properties.id);
        return leftLabel.localeCompare(rightLabel, undefined, { numeric: true });
      }),
    [edges],
  );

  const stats = useMemo(() => {
    if (sortedEdges.length === 0) return null;
    const lengths = sortedEdges.map(edge => edge.properties.geometry_length_m);
    const total = lengths.reduce((sum, value) => sum + value, 0);
    return {
      avg: Math.round(total / lengths.length),
      min: Math.round(Math.min(...lengths)),
      max: Math.round(Math.max(...lengths)),
    };
  }, [sortedEdges]);

  const normalizedQuery = query.trim().toLowerCase();
  const visibleEdges = useMemo(() => {
    if (!normalizedQuery) return sortedEdges;
    return sortedEdges.filter(edge => {
      const ref = (edge.properties.ref ?? '').toLowerCase();
      const name = (edge.properties.name ?? '').toLowerCase();
      const id = formatEdgeId(edge.properties.id).toLowerCase();
      return ref.includes(normalizedQuery) || name.includes(normalizedQuery) || id.includes(normalizedQuery);
    });
  }, [normalizedQuery, sortedEdges]);

  return (
    <InspectorPanel title={formatClusterLabel(cluster)}
      marker={<i className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: clusterColor }} aria-hidden="true" />}
      badge={<Badge variant="secondary" className="shrink-0 tabular-nums">{sortedEdges.length} 机位</Badge>}
      closeLabel="关闭机位组检查" onClose={onClose} scrollBody={false}>
      {stats && (
        <PanelSection className="shrink-0">
          <MetricGrid>
            <Card className="min-w-0 px-2 py-1.5">
              <strong className="block text-sm leading-tight font-semibold text-primary">
                {sortedEdges.length}
              </strong>
              <span className="mt-0.5 block text-[11px] text-muted-foreground">机位边</span>
            </Card>
            <Card className="min-w-0 px-2 py-1.5">
              <strong className="block text-sm leading-tight font-semibold text-foreground">
                {stats.avg} m
              </strong>
              <span className="mt-0.5 block text-[11px] text-muted-foreground">平均长度</span>
            </Card>
            <Card className="min-w-0 px-2 py-1.5">
              <strong className="block text-sm leading-tight font-semibold text-foreground">
                {stats.min === stats.max ? `${stats.min} m` : `${stats.min}–${stats.max} m`}
              </strong>
              <span className="mt-0.5 block text-[11px] text-muted-foreground">长度范围</span>
            </Card>
          </MetricGrid>

          {sortedEdges.length > 8 && (
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={query}
                aria-label="筛选机位"
                placeholder="筛选机位编号或节点…"
                className="pl-8"
                onChange={event => setQuery(event.target.value)}
              />
            </div>
          )}
        </PanelSection>
      )}

        {sortedEdges.length === 0 ? (
          <Empty className="py-12">
            <EmptyDescription>当前机位组无匹配边</EmptyDescription>
          </Empty>
        ) : visibleEdges.length === 0 ? (
          <Empty className="py-12">
            <EmptyDescription>未找到匹配 “{query.trim()}” 的机位</EmptyDescription>
          </Empty>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col px-4 py-3">
            <ScrollArea className="min-h-0 flex-1 rounded-md border border-border/70 bg-muted/20 p-1.5">
              <div className="divide-y divide-border/60 pr-2">
                {visibleEdges.map(edge => {
                  const edgeId = formatEdgeId(edge.properties.id);
                  const ref = edge.properties.ref;
                  const name = edge.properties.name && edge.properties.name !== ref ? edge.properties.name : null;
                  const lengthM = Math.round(edge.properties.geometry_length_m);
                  const sourceKey = (edge.properties.source_type ?? '').toLowerCase();
                  const sourceLabel = SOURCE_LABELS[sourceKey] ?? (edge.properties.source_type ? edge.properties.source_type.toUpperCase() : null);

                  return (
                    <div
                      key={edgeId}
                      className="group relative flex items-center gap-1 rounded-md px-2 py-2 transition-colors hover:bg-muted/60"
                    >
                      <Button
                        variant="ghost"
                        size="xs"
                        className="h-auto min-w-0 flex-1 flex-col items-stretch gap-1 px-1 py-0 text-left font-normal hover:bg-transparent"
                        title="机位详情"
                        onClick={() => onSelectEdge(edge)}
                      >
                        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-1.5">
                            <i
                              className="h-2 w-2 shrink-0 rounded-full"
                              style={{ background: clusterColor }}
                              aria-hidden="true"
                            />
                            <span className="truncate text-[13px] font-semibold text-foreground group-hover:text-primary">
                              {ref || '未编号'}
                            </span>
                            {name && (
                              <span className="truncate text-[11px] text-muted-foreground">{name}</span>
                            )}
                          </div>
                          <div className="flex shrink-0 items-center gap-1.5">
                            {sourceLabel && (
                              <Badge variant="outline" className="h-4 px-1 text-[11px] font-normal text-muted-foreground">
                                {sourceLabel}
                              </Badge>
                            )}
                            <span className="text-xs font-medium text-foreground tabular-nums">{lengthM} m</span>
                          </div>
                        </div>
                        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2 pl-3.5 text-[11px] text-muted-foreground tabular-nums">
                          <span className="truncate">
                            {String(edge.properties.u)} → {String(edge.properties.v)}
                          </span>
                          <ChevronRight className="h-3.5 w-3.5 shrink-0 opacity-45 transition-transform group-hover:translate-x-0.5 group-hover:opacity-90" />
                        </div>
                      </Button>
                      {onFocusEdge && (
                        <IconActionButton
                          size="icon-xs"
                          reveal="rail"
                          className="shrink-0"
                          label={`定位机位 ${ref || edgeId}`}
                          tooltip="定位"
                          onClick={() => onFocusEdge(edge)}
                        >
                          <Crosshair className="h-3.5 w-3.5" />
                        </IconActionButton>
                      )}
                    </div>
                  );
                })}
              </div>
            </ScrollArea>
          </div>
        )}
    </InspectorPanel>
  );
}
