import type { EdgeProperties, GeoFeature, LineGeometry, NodeId, SelectedFeature } from '@/api/types';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { Button } from '@/components/ui/button';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Toggle } from '@/components/ui/toggle';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { formatClusterLabel, formatEdgeId } from '@/domain/features';
import type { LngLat } from '@/domain/geometry';
import { computeConnectedEdgesAngles } from '@/domain/geometry';
import { EMPTY_MAP_HIGHLIGHT } from '@/features/map/types';
import type { MapHighlightState } from '@/features/map/types';
import { useSequentialInspection } from '@/features/shared/useSequentialInspection';
import { cn } from '@/lib/utils';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { ChevronDown, ChevronLeft, ChevronRight, Crosshair, RotateCcw, X } from 'lucide-react';
import { useMemo, useState } from 'react';
import { SequentialReviewSection } from './SequentialReviewSection';
import { TopologyDiagnosticsSection } from './TopologyDiagnosticsSection';
import type { DiagnosticGroup } from './TopologyDiagnosticsSection';

export type AngleMeasureEdge = GeoFeature<LineGeometry, EdgeProperties>;

interface TopologyPanelProps {
  angleMeasureActive: boolean;
  angleEdges: AngleMeasureEdge[];
  reviewedClusterId: number | null;
  onToggleAngleMeasure(): void;
  onClearAngleEdges(): void;
  onSetMapHighlight(state: MapHighlightState): void;
  onReviewCluster(clusterId: number | null): void;
  onLoadCollapse(nodeIds: NodeId[], autoPreview: boolean): void;
}

type AnomalyKey = 'isolated' | 'parallel' | 'deadend' | 'islands';

interface AnomalyItem {
  id: string;
  label: string;
  meta?: string;
  feature: SelectedFeature;
}

export function TopologyPanel({
  angleMeasureActive,
  angleEdges,
  reviewedClusterId,
  onToggleAngleMeasure,
  onClearAngleEdges,
  onSetMapHighlight,
  onReviewCluster,
  onLoadCollapse,
}: TopologyPanelProps) {
  const workbenchState = useWorkbenchState();
  const topologyOpen = useEditorStore(store => store.topologyOpen);
  const selectedFeature = useEditorStore(store => store.selected);
  const detailsOpen = useEditorStore(store => store.detailsOpen);
  const topology = workbenchState?.topology;
  const standClusters = useMemo(() => workbenchState?.stand_clusters ?? [], [workbenchState?.stand_clusters]);
  const [openAnomaly, setOpenAnomaly] = useState<AnomalyKey | null>(null);
  const [openDiagnostic, setOpenDiagnostic] = useState<DiagnosticGroup | null>(null);
  const [groupCursor, setGroupCursor] = useState<Record<AnomalyKey, number>>({
    isolated: 0,
    parallel: 0,
    deadend: 0,
    islands: 0,
  });

  const nodes = useMemo(
    () => [...(workbenchState?.nodes.features ?? [])].sort((a, b) => a.properties.id.localeCompare(b.properties.id)),
    [workbenchState?.nodes.features],
  );

  const edges = useMemo(() => workbenchState?.edges.features ?? [], [workbenchState?.edges.features]);

  const anomalyGroups = useMemo(() => {
    const isolated: AnomalyItem[] = [];
    const deadend: AnomalyItem[] = [];
    const incidentAeroways = new Map<string, Set<string>>();
    const pairBuckets = new Map<string, typeof edges>();

    for (const edge of edges) {
      const u = String(edge.properties.u);
      const v = String(edge.properties.v);
      const aeroway = String(edge.properties.aeroway ?? '');
      if (!incidentAeroways.has(u)) incidentAeroways.set(u, new Set());
      if (!incidentAeroways.has(v)) incidentAeroways.set(v, new Set());
      incidentAeroways.get(u)!.add(aeroway);
      incidentAeroways.get(v)!.add(aeroway);

      const pairKey = u <= v ? `${u}—${v}` : `${v}—${u}`;
      const bucket = pairBuckets.get(pairKey) ?? [];
      bucket.push(edge);
      pairBuckets.set(pairKey, bucket);
    }

    for (const node of nodes) {
      const id = node.properties.id;
      const deg = Number(node.properties.degree ?? 0);
      if (deg === 0) {
        isolated.push({ id, label: id, feature: node });
      } else if (deg === 1 && node.properties.node_type !== 'runway_interface') {
        const types = incidentAeroways.get(id);
        if (!types?.has('parking_position')) {
          deadend.push({ id, label: id, feature: node });
        }
      }
    }

    const parallel: AnomalyItem[] = [];
    for (const [pairKey, bucket] of [...pairBuckets.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
      if (bucket.length >= 2) {
        parallel.push({
          id: pairKey,
          label: pairKey,
          meta: `${bucket.length} 条`,
          feature: bucket[0],
        });
      }
    }

    const islands: AnomalyItem[] = [];
    if (topology && topology.component_count > 1) {
      const sortedComponents = [...topology.components].sort((a, b) => b.size - a.size);
      for (const comp of sortedComponents.slice(1)) {
        const node = nodes.find(item => comp.node_ids.includes(item.properties.id));
        if (node) {
          islands.push({
            id: `comp-${comp.index}`,
            label: `分量 ${comp.index}`,
            meta: `${comp.size} 节点`,
            feature: node,
          });
        }
      }
    }

    return { isolated, parallel, deadend, islands };
  }, [nodes, edges, topology]);

  const nodePositions = useMemo(() => {
    const map = new Map<string, LngLat>();
    for (const node of nodes) {
      map.set(node.properties.id, node.geometry.coordinates);
    }
    return map;
  }, [nodes]);

  const angleResults = useMemo(() => {
    if (angleEdges.length !== 2) return null;
    const [first, second] = angleEdges;
    return computeConnectedEdgesAngles(
      { u: String(first.properties.u), v: String(first.properties.v), coordinates: first.geometry.coordinates },
      { u: String(second.properties.u), v: String(second.properties.v), coordinates: second.geometry.coordinates },
      nodePositions,
    );
  }, [angleEdges, nodePositions]);

  const clusterReviewIndex = useMemo(
    () =>
      reviewedClusterId === null
        ? -1
        : standClusters.findIndex(cluster => cluster.c_id === reviewedClusterId),
    [reviewedClusterId, standClusters],
  );

  const focusAnomaly = (key: AnomalyKey, index: number) => {
    const list = anomalyGroups[key];
    const item = list[index];
    if (!item) return;
    setGroupCursor(current => ({ ...current, [key]: index }));
    editorActions.selectFeature({ value: item.feature, focus: true });
  };

  const showClusterReview = (index: number) => {
    const cluster = standClusters[index];
    if (!cluster) return;
    setOpenAnomaly(null);
    setOpenDiagnostic(null);
    onReviewCluster(cluster.c_id);
  };

  const activeAnomalyItems = openAnomaly ? anomalyGroups[openAnomaly] : [];
  const activeAnomalyCursor = openAnomaly ? (groupCursor[openAnomaly] ?? 0) : 0;

  const anomalyInspection = useSequentialInspection({
    count: activeAnomalyItems.length,
    cursor: activeAnomalyCursor,
    active: Boolean(topologyOpen && topology && openAnomaly !== null),
    category: '异常定位巡检',
    onSelect: index => {
      if (openAnomaly) focusAnomaly(openAnomaly, index);
    },
    onExit: () => {
      setOpenAnomaly(null);
      editorActions.selectFeature({ value: null });
    },
  });

  useSequentialInspection({
    count: standClusters.length,
    cursor: Math.max(0, clusterReviewIndex),
    active: Boolean(topologyOpen && topology && clusterReviewIndex >= 0),
    category: '机位聚类巡检',
    onSelect: showClusterReview,
    onExit: () => {
      if (selectedFeature && detailsOpen) {
        editorActions.selectFeature({ value: null });
      } else {
        onReviewCluster(null);
      }
    },
  });

  const handleOpenDiagnosticChange = (group: DiagnosticGroup | null) => {
    setOpenDiagnostic(group);
    if (group !== null) {
      setOpenAnomaly(null);
      if (reviewedClusterId !== null) onReviewCluster(null);
    }
  };

  const handleLoadCollapse = (nodeIds: NodeId[], autoPreview: boolean) => {
    setOpenAnomaly(null);
    setOpenDiagnostic(null);
    onLoadCollapse(nodeIds, autoPreview);
  };

  if (!topologyOpen || !topology) return null;

  const summaryMetrics = [
    {
      label: '连通分量',
      value: topology.component_count,
      tone: topology.component_count > 1 ? 'text-accent-amber' : 'text-accent-teal',
    },
    { label: '最大分量', value: topology.largest_component, tone: 'text-accent-teal' },
    { label: '度为 1', value: topology.dangling_count, tone: 'text-accent-amber' },
    { label: '机位聚类', value: standClusters.length, tone: 'text-primary' },
  ];

  const anomalyRows: Array<{ key: AnomalyKey; label: string; items: AnomalyItem[] }> = [
    { key: 'isolated', label: '孤立节点', items: anomalyGroups.isolated },
    { key: 'parallel', label: '平行边组', items: anomalyGroups.parallel },
    { key: 'deadend', label: '断头滑行道', items: anomalyGroups.deadend },
    ...(anomalyGroups.islands.length > 0
      ? [{ key: 'islands' as const, label: '离散孤岛', items: anomalyGroups.islands }]
      : []),
  ];

  return (
    <aside className="relative z-[900] col-start-1 row-start-2 flex h-full min-h-0 min-w-0 flex-col border-r border-border bg-muted">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <h2 className="m-0 text-[15px] font-semibold text-foreground">拓扑概览</h2>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label="关闭拓扑概览"
          onClick={() => editorActions.setPanel({ panel: 'topologyOpen', value: false })}
        >
          <X className="h-4 w-4" />
        </Button>
      </div>

      <ScrollArea className="min-h-0 flex-1">
        <div className="divide-y divide-border px-4">
          <div className="grid grid-cols-2 gap-2 py-4 tabular-nums">
            {summaryMetrics.map(metric => (
              <div key={metric.label} className="rounded-md border border-border/70 bg-background px-2.5 py-2">
                <strong className={cn('block text-lg leading-tight font-semibold', metric.tone)}>
                  {metric.value}
                </strong>
                <span className="mt-0.5 block text-[11px] text-muted-foreground">{metric.label}</span>
              </div>
            ))}
          </div>

          <section className="space-y-1.5 py-4">
            <h3 className="m-0 text-xs font-semibold text-foreground">异常定位</h3>
            <div className="space-y-1 text-xs tabular-nums">
              {anomalyRows.map(({ key, label, items }) => {
                const count = items.length;
                const isOpen = openAnomaly === key && count > 0;
                const cursor = isOpen
                  ? anomalyInspection.safeCursor
                  : Math.min(groupCursor[key] ?? 0, Math.max(0, count - 1));
                return (
                  <div key={key} className="rounded-md">
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={count === 0}
                      className={cn(
                        'h-7 w-full justify-between px-2 font-normal',
                        isOpen && 'bg-background shadow-2xs',
                        count === 0 && 'opacity-70',
                      )}
                      onClick={() => {
                        if (isOpen) {
                          setOpenAnomaly(null);
                          editorActions.selectFeature({ value: null });
                        } else {
                          setOpenDiagnostic(null);
                          if (reviewedClusterId !== null) onReviewCluster(null);
                          onSetMapHighlight(EMPTY_MAP_HIGHLIGHT);
                          setOpenAnomaly(key);
                          focusAnomaly(key, cursor);
                        }
                      }}
                    >
                      <span className="flex items-center gap-1 text-muted-foreground">
                        {count > 0 && (
                          <ChevronDown
                            className={cn('h-3 w-3 transition-transform', !isOpen && '-rotate-90')}
                          />
                        )}
                        {label}
                      </span>
                      <span
                        className={cn(
                          count > 0 ? 'font-semibold text-accent-amber' : 'text-muted-foreground',
                        )}
                      >
                        {count}
                      </span>
                    </Button>

                    {isOpen && (() => {
                      const pageSize = 50;
                      const windowStart = count > pageSize ? Math.max(0, Math.min(cursor - 20, count - pageSize)) : 0;
                      const windowEnd = Math.min(count, windowStart + pageSize);
                      const visibleItems = items.slice(windowStart, windowEnd);
                      return (
                        <div className="mt-1 space-y-1 rounded-md border border-border/70 bg-background p-1.5">
                          <div className="flex items-center justify-between px-1 text-[11px] text-muted-foreground">
                            <span>
                              {cursor + 1} / {count}
                              {count > pageSize ? ` · 第 ${windowStart + 1}–${windowEnd} 项` : ''}
                            </span>
                            <div className="flex items-center gap-0.5">
                              <IconActionButton
                                size="icon-xs"
                                className="h-5 w-5"
                                label={`上一个${label}`}
                                disabled={!anomalyInspection.canPrev}
                                onClick={anomalyInspection.stepPrev}
                              >
                                <ChevronLeft className="h-3 w-3" />
                              </IconActionButton>
                              <IconActionButton
                                size="icon-xs"
                                className="h-5 w-5"
                                label={`下一个${label}`}
                                disabled={!anomalyInspection.canNext}
                                onClick={anomalyInspection.stepNext}
                              >
                                <ChevronRight className="h-3 w-3" />
                              </IconActionButton>
                            </div>
                          </div>
                          <div className="max-h-36 space-y-0.5 overflow-auto">
                            {visibleItems.map((item, offset) => {
                              const idx = windowStart + offset;
                              return (
                                <Button
                                  key={item.id}
                                  variant={idx === cursor ? 'secondary' : 'ghost'}
                                  size="xs"
                                  className="h-6 w-full justify-between px-2 font-normal"
                                  onClick={() => focusAnomaly(key, idx)}
                                >
                                  <span className="truncate font-mono text-[11px]">{item.label}</span>
                                  <span className="flex shrink-0 items-center gap-1 text-[11px] text-muted-foreground">
                                    {item.meta}
                                    <Crosshair className="h-3 w-3 opacity-60" />
                                  </span>
                                </Button>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })()}
                  </div>
                );
              })}
            </div>
          </section>

          <TopologyDiagnosticsSection
            nodes={nodes}
            edges={edges}
            openGroup={openDiagnostic}
            onOpenGroupChange={handleOpenDiagnosticChange}
            onSetMapHighlight={onSetMapHighlight}
            onLoadCollapse={handleLoadCollapse}
          />

          <section className="space-y-2.5 py-4">
            <div className="flex items-center justify-between gap-2">
              <h3 className="m-0 text-xs font-semibold text-foreground">转角测量</h3>
              <div className="flex items-center gap-1">
                {angleEdges.length > 0 && (
                  <IconActionButton
                    variant="ghost"
                    size="icon-xs"
                    className="h-6 w-6 text-muted-foreground hover:text-foreground"
                    label="清空测角边"
                    tooltip="清空已选边"
                    onClick={onClearAngleEdges}
                  >
                    <RotateCcw className="h-3 w-3" />
                  </IconActionButton>
                )}
                <Toggle
                  variant="outline"
                  size="sm"
                  pressed={angleMeasureActive}
                  aria-label={`${angleMeasureActive ? '关闭' : '开启'}转角测量`}
                  aria-pressed={angleMeasureActive}
                  onClick={onToggleAngleMeasure}
                >
                  {angleMeasureActive ? '测角中' : '开启'}
                </Toggle>
              </div>
            </div>
            {(angleMeasureActive || angleEdges.length > 0) && (
              <div className="space-y-2 rounded-md border border-border/70 bg-background p-2.5 text-xs">
                {angleEdges.length === 0 && (
                  <p className="m-0 text-[11px] text-muted-foreground">请在地图上依次点击两条相连的边</p>
                )}
                {angleEdges.length >= 1 && (
                  <div className="space-y-1 font-mono text-[11px] text-muted-foreground">
                    <div className="flex items-center justify-between gap-2">
                      <span>边 1</span>
                      <span className="truncate text-foreground">{formatEdgeId(angleEdges[0].properties.id)}</span>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span>边 2</span>
                      <span className="truncate text-foreground">
                        {angleEdges[1] ? formatEdgeId(angleEdges[1].properties.id) : '待选择…'}
                      </span>
                    </div>
                  </div>
                )}
                {angleResults !== null && angleResults.length === 0 && (
                  <p className="m-0 text-[11px] text-destructive">两条边没有共享节点，请重新选择相连的边</p>
                )}
                {angleResults !== null && angleResults.length > 0 && (
                  <div className="space-y-1.5 border-t border-border/60 pt-2 tabular-nums">
                    {angleResults.map(item => (
                      <div key={item.sharedNodeId} className="space-y-0.5">
                        <div className="flex items-baseline justify-between gap-2">
                          <span className="text-[11px] text-muted-foreground">转角（偏转）</span>
                          <strong className="text-sm font-semibold text-primary">{item.turnDegrees.toFixed(1)}°</strong>
                        </div>
                        <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
                          <span>夹角 {item.interiorDegrees.toFixed(1)}°</span>
                          <span className="font-mono">节点 {item.sharedNodeId}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>

          <SequentialReviewSection
            title="逐机位聚类检查"
            total={standClusters.length}
            currentIndex={clusterReviewIndex}
            currentLabel={
              clusterReviewIndex >= 0 && standClusters[clusterReviewIndex]
                ? `${formatClusterLabel(standClusters[clusterReviewIndex])}（${standClusters[clusterReviewIndex].stands.length}）`
                : undefined
            }
            onStart={() => showClusterReview(0)}
            onStop={() => onReviewCluster(null)}
            onPrev={() => showClusterReview(clusterReviewIndex - 1)}
            onNext={() => showClusterReview(clusterReviewIndex + 1)}
          />
        </div>
      </ScrollArea>
    </aside>
  );
}
