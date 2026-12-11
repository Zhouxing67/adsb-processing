import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { api } from '@/api/client';
import type { EdgeProperties, GeoFeature, LineGeometry, NodeId, NodeProperties, PointGeometry } from '@/api/types';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { Button } from '@/components/ui/button';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { isSameEdge } from '@/domain/features';
import { MAP_OVERLAY_COLORS } from '@/domain/palette';
import { EMPTY_MAP_HIGHLIGHT } from '@/features/map/types';
import type { MapHighlightState, MapPreviewLine } from '@/features/map/types';
import { useSequentialInspection } from '@/features/shared/useSequentialInspection';
import { cn } from '@/lib/utils';
import { showStatus } from '@/state/notifications/useStatusStore';
import { useQuery } from '@tanstack/react-query';
import { CaretDown as ChevronDown, CaretLeft as ChevronLeft, CaretRight as ChevronRight, Crosshair, ArrowsInSimple as Minimize2 } from '@phosphor-icons/react';
import { useMemo, useState } from 'react';
import { graphQueryKeys } from '@/api/graphQueryKeys';
import type { ComplexJunctionCluster, SharpTurnIssue } from '@/api/types';

export type DiagnosticGroup = 'sharp' | 'complex';
type SharpFilter = 'short' | 'parking';

interface TopologyDiagnosticsSectionProps {
  nodes: GeoFeature<PointGeometry, NodeProperties>[];
  edges: GeoFeature<LineGeometry, EdgeProperties>[];
  openGroup: DiagnosticGroup | null;
  onOpenGroupChange(group: DiagnosticGroup | null): void;
  onSetMapHighlight(state: MapHighlightState): void;
  onLoadCollapse?(nodeIds: NodeId[], autoPreview: boolean): void;
}

export function TopologyDiagnosticsSection({
  nodes,
  edges,
  openGroup,
  onOpenGroupChange,
  onSetMapHighlight,
  onLoadCollapse,
}: TopologyDiagnosticsSectionProps) {
  const workbenchState = useWorkbenchState();
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const revision = workbenchState?.revision ?? 0;
  const canEdit = Boolean(workbenchState?.capabilities.can_edit_graph);

  const [sharpFilter, setSharpFilter] = useState<SharpFilter>('short');
  const [sharpCursor, setSharpCursor] = useState(0);
  const [complexCursor, setComplexCursor] = useState(0);

  const diagnosticsQuery = useQuery({
    queryKey: graphQueryKeys.topologyDiagnostics(revision, 130, 60),
    queryFn: ({ signal }) => api.topologyDiagnostics({ max_turn_angle_deg: 130, short_edge_m: 60 }, signal),
    enabled: Boolean(topologyOpen && canEdit),
    staleTime: Infinity,
  });

  const nodeById = useMemo(() => {
    const map = new Map<string, GeoFeature<PointGeometry, NodeProperties>>();
    for (const node of nodes) {
      map.set(node.properties.id, node);
    }
    return map;
  }, [nodes]);

  const { shortTurns, parkingTurns, actionableSharpCount } = useMemo(() => {
    const raw = diagnosticsQuery.data?.sharp_turns ?? [];
    const short: SharpTurnIssue[] = [];
    const parking: SharpTurnIssue[] = [];
    let actionable = 0;
    for (const item of raw) {
      if (item.involves_short_edge) short.push(item);
      if (item.involves_parking) parking.push(item);
      if (item.involves_short_edge || item.involves_parking) actionable += 1;
    }
    return { shortTurns: short, parkingTurns: parking, actionableSharpCount: actionable };
  }, [diagnosticsQuery.data?.sharp_turns]);

  const sharpTurns = sharpFilter === 'short' ? shortTurns : parkingTurns;

  const complexJunctions = useMemo(
    () => diagnosticsQuery.data?.complex_junctions ?? [],
    [diagnosticsQuery.data?.complex_junctions],
  );

  const focusSharpTurn = (index: number, list: SharpTurnIssue[] = sharpTurns) => {
    const issue = list[index];
    if (!issue) return;
    setSharpCursor(index);
    const node = nodeById.get(issue.node_id);
    const nodeIdStr = String(issue.node_id);
    const overlays: MapPreviewLine[] = [];
    for (const edge of edges) {
      const isBlocked = isSameEdge(edge.properties, issue.edge_a) || isSameEdge(edge.properties, issue.edge_b);
      if (isBlocked) {
        overlays.push({
          geometry: edge.geometry,
          color: MAP_OVERLAY_COLORS.blockedTurn,
          emphasis: true,
        });
      } else if (String(edge.properties.u) === nodeIdStr || String(edge.properties.v) === nodeIdStr) {
        overlays.push({
          geometry: edge.geometry,
          color: MAP_OVERLAY_COLORS.mutedContext,
          emphasis: false,
        });
      }
    }
    onSetMapHighlight({ overlays, suppressIncident: true });
    if (node) {
      surfaceBrowseActions.selectFeature({ value: node, focus: true });
    }
    showStatus(`受阻转角 ${index + 1} / ${list.length}，节点 ${issue.node_id}，转角 ${issue.turn_angle_deg.toFixed(1)}°`);
  };

  const focusComplexJunction = (index: number, list: ComplexJunctionCluster[] = complexJunctions) => {
    const cluster = list[index];
    if (!cluster) return;
    setComplexCursor(index);
    const idSet = new Set(cluster.node_ids);
    const matchedEdges = edges.filter(
      edge => idSet.has(String(edge.properties.u)) && idSet.has(String(edge.properties.v)),
    );
    onSetMapHighlight({
      overlays: matchedEdges.map(edge => ({
        geometry: edge.geometry,
        color: MAP_OVERLAY_COLORS.warningCluster,
        emphasis: false,
      })),
    });
    const firstNode = nodeById.get(cluster.node_ids[0]);
    if (firstNode) {
      surfaceBrowseActions.selectFeature({ value: firstNode, focus: true });
    }
    showStatus(`复杂路口 ${index + 1} / ${list.length}，含 ${cluster.node_ids.length} 个节点、${cluster.cycle_count} 个环，直径 ${cluster.diameter_m}m`);
  };

  const closeDiagnostics = () => {
    onOpenGroupChange(null);
    onSetMapHighlight(EMPTY_MAP_HIGHLIGHT);
    surfaceBrowseActions.selectFeature({ value: null });
  };

  const sharpInspection = useSequentialInspection({
    count: sharpTurns.length,
    cursor: sharpCursor,
    active: Boolean(topologyOpen && canEdit && diagnosticsQuery.isSuccess && openGroup === 'sharp'),
    category: '受阻转角巡检',
    onSelect: index => focusSharpTurn(index),
    onExit: closeDiagnostics,
  });

  const complexInspection = useSequentialInspection({
    count: complexJunctions.length,
    cursor: complexCursor,
    active: Boolean(topologyOpen && canEdit && diagnosticsQuery.isSuccess && openGroup === 'complex'),
    category: '复杂路口巡检',
    onSelect: index => focusComplexJunction(index),
    onExit: closeDiagnostics,
  });

  if (!canEdit) return null;

  if (diagnosticsQuery.isError || !diagnosticsQuery.data) {
    return <section className="space-y-1.5 py-4">
      <h3 className="m-0 text-xs font-semibold text-foreground">路径匹配诊断（130°）</h3>
      {diagnosticsQuery.isError ? <Alert variant="destructive">
        <AlertDescription>{diagnosticsQuery.error instanceof Error ? diagnosticsQuery.error.message : '诊断读取失败'}</AlertDescription>
        <Button variant="outline" size="sm" onClick={() => void diagnosticsQuery.refetch()}>重试</Button>
      </Alert> : <p role="status" className="text-xs text-muted-foreground">正在读取诊断…</p>}
    </section>;
  }

  const totalSharp = actionableSharpCount;
  const safeSharpCursor = sharpInspection.safeCursor;
  const safeComplexCursor = complexInspection.safeCursor;

  const renderWindow = <T,>(items: T[], cursor: number) => {
    const pageSize = 40;
    const start = items.length > pageSize ? Math.max(0, Math.min(cursor - 15, items.length - pageSize)) : 0;
    const end = Math.min(items.length, start + pageSize);
    return { start, end, visible: items.slice(start, end) };
  };

  const sharpWindow = renderWindow(sharpTurns, safeSharpCursor);
  const complexWindow = renderWindow(complexJunctions, safeComplexCursor);

  return (
    <section className="space-y-1.5 py-4">
      <div className="flex items-center justify-between">
        <h3 className="m-0 text-xs font-semibold text-foreground">路径匹配诊断（130°）</h3>
        {diagnosticsQuery.isFetching && (
          <span className="text-[11px] text-muted-foreground">计算中…</span>
        )}
      </div>

      <div className="space-y-1 text-xs tabular-nums">
        {/* Sharp turns (> 130 deg) */}
        <div className="rounded-md">
          <Button
            variant="ghost"
            size="sm"
            disabled={totalSharp === 0}
            className={cn(
              'h-7 w-full justify-between px-2 font-normal',
              openGroup === 'sharp' && totalSharp > 0 && 'bg-background shadow-2xs',
              totalSharp === 0 && 'opacity-70',
            )}
            onClick={() => {
              if (openGroup === 'sharp') {
                closeDiagnostics();
              } else {
                const initialFilter: SharpFilter =
                  sharpFilter === 'short' && shortTurns.length === 0 && parkingTurns.length > 0
                    ? 'parking'
                    : sharpFilter === 'parking' && parkingTurns.length === 0 && shortTurns.length > 0
                      ? 'short'
                      : sharpFilter;
                const initialList = initialFilter === 'short' ? shortTurns : parkingTurns;
                const initialCursor = Math.min(sharpCursor, Math.max(0, initialList.length - 1));
                setSharpFilter(initialFilter);
                onOpenGroupChange('sharp');
                focusSharpTurn(initialCursor, initialList);
              }
            }}
          >
            <span className="flex items-center gap-1 text-muted-foreground">
              {totalSharp > 0 && (
                <ChevronDown className={cn('h-3 w-3 transition-transform', openGroup !== 'sharp' && '-rotate-90')} />
              )}
              受阻转角（&gt; 130°）
            </span>
            <span className={cn(totalSharp > 0 ? 'font-semibold text-destructive' : 'text-muted-foreground')}>
              {totalSharp}
            </span>
          </Button>

          {openGroup === 'sharp' && totalSharp > 0 && (
            <div className="mt-1 space-y-1.5 rounded-md border border-border/70 bg-background p-1.5">
              <div className="flex items-center gap-1">
                {(
                  [
                    { key: 'short', label: '短边', count: shortTurns.length },
                    { key: 'parking', label: '涉机位', count: parkingTurns.length },
                  ] as const
                ).map(tab => (
                  <Button
                    key={tab.key}
                    variant={sharpFilter === tab.key ? 'secondary' : 'ghost'}
                    size="xs"
                    className="h-5 flex-1 px-1 text-[11px] font-normal tabular-nums"
                    onClick={() => {
                      const nextList = tab.key === 'short' ? shortTurns : parkingTurns;
                      setSharpFilter(tab.key);
                      setSharpCursor(0);
                      if (nextList.length > 0) {
                        focusSharpTurn(0, nextList);
                      } else {
                        onSetMapHighlight(EMPTY_MAP_HIGHLIGHT);
                      }
                    }}
                  >
                    {tab.label} ({tab.count})
                  </Button>
                ))}
              </div>

              {sharpTurns.length === 0 ? (
                <p className="m-0 px-1 py-1 text-[11px] text-muted-foreground">当前筛选下无受阻转角</p>
              ) : (
                <>
                  <div className="flex items-center justify-between px-1 text-[11px] text-muted-foreground">
                    <span>
                      {safeSharpCursor + 1} / {sharpTurns.length}
                    </span>
                    <div className="flex items-center gap-0.5">
                      <IconActionButton
                        size="icon-xs"
                        className="h-5 w-5"
                        label="上一个受阻转角"
                        disabled={!sharpInspection.canPrev}
                        onClick={sharpInspection.stepPrev}
                      >
                        <ChevronLeft className="h-3 w-3" />
                      </IconActionButton>
                      <IconActionButton
                        size="icon-xs"
                        className="h-5 w-5"
                        label="下一个受阻转角"
                        disabled={!sharpInspection.canNext}
                        onClick={sharpInspection.stepNext}
                      >
                        <ChevronRight className="h-3 w-3" />
                      </IconActionButton>
                    </div>
                  </div>
                  <div className="max-h-40 space-y-0.5 overflow-auto">
                    {sharpWindow.visible.map((issue, offset) => {
                      const idx = sharpWindow.start + offset;
                      return (
                        <div key={issue.issue_id} className="flex items-center gap-0.5">
                          <Button
                            variant={idx === safeSharpCursor ? 'secondary' : 'ghost'}
                            size="xs"
                            className="h-6 min-w-0 flex-1 justify-between px-1.5 font-normal"
                            onClick={() => focusSharpTurn(idx)}
                          >
                            <span className="truncate font-mono text-[11px]">{issue.node_id}</span>
                            <span className="flex shrink-0 items-center gap-1 text-[11px] text-destructive">
                              {issue.turn_angle_deg.toFixed(0)}°
                              <Crosshair className="h-3 w-3 opacity-60" />
                            </span>
                          </Button>
                          {issue.suggested_nodes.length >= 2 && (
                            <IconActionButton
                              size="icon-xs"
                              className="h-6 w-6 shrink-0"
                              label="载入简化拓扑"
                              onClick={() => onLoadCollapse?.(issue.suggested_nodes, true)}
                            >
                              <Minimize2 className="h-3 w-3" />
                            </IconActionButton>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </>
              )}
            </div>
          )}
        </div>

        {/* Complex junctions (short-edge micro-cycles) */}
        <div className="rounded-md">
          <Button
            variant="ghost"
            size="sm"
            disabled={complexJunctions.length === 0}
            className={cn(
              'h-7 w-full justify-between px-2 font-normal',
              openGroup === 'complex' && complexJunctions.length > 0 && 'bg-background shadow-2xs',
              complexJunctions.length === 0 && 'opacity-70',
            )}
            onClick={() => {
              if (openGroup === 'complex') {
                closeDiagnostics();
              } else {
                onOpenGroupChange('complex');
                focusComplexJunction(safeComplexCursor);
              }
            }}
          >
            <span className="flex items-center gap-1 text-muted-foreground">
              {complexJunctions.length > 0 && (
                <ChevronDown className={cn('h-3 w-3 transition-transform', openGroup !== 'complex' && '-rotate-90')} />
              )}
              复杂路口（微环簇）
            </span>
            <span
              className={cn(
                complexJunctions.length > 0 ? 'font-semibold text-accent-amber' : 'text-muted-foreground',
              )}
            >
              {complexJunctions.length}
            </span>
          </Button>

          {openGroup === 'complex' && complexJunctions.length > 0 && (
            <div className="mt-1 space-y-1.5 rounded-md border border-border/70 bg-background p-1.5">
              <div className="flex items-center justify-between px-1 text-[11px] text-muted-foreground">
                <span>
                  {safeComplexCursor + 1} / {complexJunctions.length}
                </span>
                <div className="flex items-center gap-0.5">
                  <IconActionButton
                    size="icon-xs"
                    className="h-5 w-5"
                    label="上一个复杂路口"
                    disabled={!complexInspection.canPrev}
                    onClick={complexInspection.stepPrev}
                  >
                    <ChevronLeft className="h-3 w-3" />
                  </IconActionButton>
                  <IconActionButton
                    size="icon-xs"
                    className="h-5 w-5"
                    label="下一个复杂路口"
                    disabled={!complexInspection.canNext}
                    onClick={complexInspection.stepNext}
                  >
                    <ChevronRight className="h-3 w-3" />
                  </IconActionButton>
                </div>
              </div>
              <div className="max-h-40 space-y-0.5 overflow-auto">
                {complexWindow.visible.map((cluster, offset) => {
                  const idx = complexWindow.start + offset;
                  return (
                    <div key={cluster.cluster_id} className="flex items-center gap-0.5">
                      <Button
                        variant={idx === safeComplexCursor ? 'secondary' : 'ghost'}
                        size="xs"
                        className="h-6 min-w-0 flex-1 justify-between px-1.5 font-normal"
                        onClick={() => focusComplexJunction(idx)}
                      >
                        <span className="truncate text-[11px]">
                          {cluster.node_ids.length} 个节点，{cluster.cycle_count} 个环
                        </span>
                        <span className="shrink-0 text-[11px] text-muted-foreground">
                          {cluster.diameter_m}m
                        </span>
                      </Button>
                      <IconActionButton
                        size="icon-xs"
                        className="h-6 w-6 shrink-0"
                        label="载入简化"
                        onClick={() => onLoadCollapse?.(cluster.node_ids, true)}
                      >
                        <Minimize2 className="h-3 w-3" />
                      </IconActionButton>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
