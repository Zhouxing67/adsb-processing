import { IconActionButton } from '@/components/ui/workbench-shell';
import type { EdgeIdentity, NodeId } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Toggle } from '@/components/ui/toggle';
import { MAP_OVERLAY_COLORS } from '@/domain/palette';
import type { MapPreviewLine } from '@/features/map/types';
import { cn } from '@/lib/utils';
import { Warning as AlertTriangle, CheckCircle as CheckCircle2, CaretDown as ChevronDown, Crosshair, X } from '@phosphor-icons/react';
import { useEffect, useMemo, useState } from 'react';
import type { CollapsePreview } from './types';

interface CollapseNodesDialogProps {
  preview: CollapsePreview;
  pickingHub: boolean;
  onTogglePickHub(next: boolean): void;
  onSelectHubNode(nodeId: NodeId): void;
  onPreview(overlays: MapPreviewLine[]): void;
  onConfirm(): Promise<void>;
  onClose(): void;
}

const strategyLabels: Record<CollapsePreview['reconnected_edges'][number]['strategy'], string> = {
  unchanged: '原样保留',
  coincident: '重合直连',
  source_extend: '同源延伸',
  manual_bridge: '平滑桥接',
};

const HUB_POINT_COLOR = MAP_OVERLAY_COLORS.hubPoint;

function edgeKey(edge: EdgeIdentity): string {
  const [a, b] = String(edge.u) <= String(edge.v) ? [edge.u, edge.v] : [edge.v, edge.u];
  return `${a}|${b}|${edge.key}`;
}

function turnCheckKey(check: CollapsePreview['turn_checks'][number]): string {
  return `${edgeKey(check.edge_a)}::${edgeKey(check.edge_b)}`;
}

export function CollapseNodesDialog({
  preview,
  pickingHub,
  onTogglePickHub,
  onSelectHubNode,
  onPreview,
  onConfirm,
  onClose,
}: CollapseNodesDialogProps) {
  const [hoveredTurnState, setHoveredTurnState] = useState<{ preview: CollapsePreview; key: string | null }>({
    preview,
    key: null,
  });
  const [pinnedTurnState, setPinnedTurnState] = useState<{ preview: CollapsePreview; key: string | null }>({
    preview,
    key: null,
  });
  const [hoveredEdgeState, setHoveredEdgeState] = useState<{ preview: CollapsePreview; key: string | null }>({
    preview,
    key: null,
  });
  const [showPassableTurns, setShowPassableTurns] = useState(false);
  const [showReconnectedEdges, setShowReconnectedEdges] = useState(false);

  const hoveredTurnKey = hoveredTurnState.preview === preview ? hoveredTurnState.key : null;
  const pinnedTurnKey = pinnedTurnState.preview === preview ? pinnedTurnState.key : null;
  const hoveredEdgeKey = hoveredEdgeState.preview === preview ? hoveredEdgeState.key : null;

  const activeTurnCheck = useMemo(() => {
    const key = hoveredTurnKey ?? pinnedTurnKey;
    if (!key) return null;
    return preview.turn_checks.find(item => turnCheckKey(item) === key) ?? null;
  }, [preview.turn_checks, hoveredTurnKey, pinnedTurnKey]);

  const { blockedTurns, passableTurns } = useMemo(() => {
    const blocked: CollapsePreview['turn_checks'] = [];
    const passable: CollapsePreview['turn_checks'] = [];
    for (const check of preview.turn_checks) {
      if (check.passable) passable.push(check);
      else blocked.push(check);
    }
    return { blockedTurns: blocked, passableTurns: passable };
  }, [preview.turn_checks]);

  useEffect(() => {
    const highlightedEdges = new Set<string>();
    let highlightColor: string = MAP_OVERLAY_COLORS.reconnectedEdge;
    if (activeTurnCheck) {
      highlightedEdges.add(edgeKey(activeTurnCheck.edge_a));
      highlightedEdges.add(edgeKey(activeTurnCheck.edge_b));
      highlightColor = activeTurnCheck.passable ? MAP_OVERLAY_COLORS.passableTurn : MAP_OVERLAY_COLORS.blockedTurn;
    } else if (hoveredEdgeKey) {
      highlightedEdges.add(hoveredEdgeKey);
      highlightColor = MAP_OVERLAY_COLORS.hoveredEdge;
    }
    const hasFocus = highlightedEdges.size > 0;

    const overlays: MapPreviewLine[] = [
      ...preview.removed_internal_edges.map(item => ({
        geometry: item.geometry,
        color: MAP_OVERLAY_COLORS.removedEdge,
        dashed: true,
      })),
      ...preview.reconnected_edges.map(item => {
        const key = edgeKey(item.original_edge);
        const focused = highlightedEdges.has(key);
        return {
          geometry: item.geometry,
          color: focused ? highlightColor : hasFocus ? MAP_OVERLAY_COLORS.mutedContext : MAP_OVERLAY_COLORS.reconnectedEdge,
          emphasis: focused || !hasFocus,
        };
      }),
      {
        geometry: { type: 'Point' as const, coordinates: preview.hub_position },
        color: HUB_POINT_COLOR,
        emphasis: true,
      },
    ];
    onPreview(overlays);
    return () => onPreview([]);
  }, [preview, activeTurnCheck, hoveredEdgeKey, onPreview]);

  useKeyboardShortcuts(
    [
      {
        key: 'Escape', allowInInput: true,
        label: pickingHub ? '退出点选汇聚中心' : '关闭简化拓扑预览',
        category: '确认面板',
        onTrigger: () => {
          if (pickingHub) onTogglePickHub(false);
          else onClose();
        },
      },
      ...(!pickingHub
        ? [
            {
              key: 'Enter',
              label: '确认简化拓扑',
              category: '确认面板',
              ignoreInButton: true,
              onTrigger: () => void onConfirm(),
            },
          ]
        : []),
    ],
    { scope: 'dialog' },
  );

  const selectedRadio = preview.is_new_hub ? '__custom__' : String(preview.hub_node_id ?? '');

  const summaryMetrics = [
    { label: '移除节点', value: preview.removed_node_ids.length, tone: 'text-foreground' },
    { label: '清除内部边', value: preview.removed_internal_edges.length, tone: 'text-destructive' },
    { label: '重接外部边', value: preview.reconnected_edges.length, tone: 'text-accent-teal' },
  ];

  const renderTurnRow = (check: CollapsePreview['turn_checks'][number]) => {
    const key = turnCheckKey(check);
    const pinned = pinnedTurnKey === key;
    return (
      <Button
        key={key}
        variant="ghost"
        size="xs"
        className={cn(
          'h-6 w-full justify-between px-2 text-[11px] font-normal tabular-nums',
          check.passable
            ? 'text-foreground hover:bg-accent'
            : 'bg-destructive/10 font-medium text-destructive hover:bg-destructive/20 hover:text-destructive',
          pinned && 'ring-1 ring-primary',
        )}
        onMouseEnter={() => setHoveredTurnState({ preview, key })}
        onMouseLeave={() =>
          setHoveredTurnState(current => (current.preview === preview && current.key === key ? { preview, key: null } : current))
        }
        onClick={() =>
          setPinnedTurnState(current => ({
            preview,
            key: current.preview === preview && current.key === key ? null : key,
          }))
        }
      >
        <span className="truncate font-mono">
          {check.outer_a} ↔ {check.outer_b}
        </span>
        <span className="shrink-0">
          {check.turn_angle_deg.toFixed(1)}° {check.passable ? '✓' : '✕'}
        </span>
      </Button>
    );
  };

  return (
    <aside className="details relative flex h-full w-full flex-col bg-background">
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-border px-5">
        <h2 className="m-0 text-[15px] font-semibold text-foreground">简化拓扑预览</h2>
        <IconActionButton variant="ghost" size="icon-xs" label="关闭" onClick={onClose}>
          <X className="h-4 w-4" />
        </IconActionButton>
      </div>

      <ScrollArea className="min-h-0 flex-1">
        <div className="space-y-4 p-5 text-xs">
          <div className="grid grid-cols-3 gap-2 tabular-nums">
            {summaryMetrics.map(metric => (
              <div key={metric.label} className="rounded-md border border-border/70 bg-muted/30 px-2.5 py-2">
                <strong className={cn('block text-base leading-tight font-semibold', metric.tone)}>
                  {metric.value}
                </strong>
                <span className="mt-0.5 block text-[11px] text-muted-foreground">{metric.label}</span>
              </div>
            ))}
          </div>

          <section className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <h3 className="m-0 flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <span
                  className="inline-block h-2.5 w-2.5 shrink-0 rounded-full border border-background shadow-2xs"
                  style={{ backgroundColor: HUB_POINT_COLOR }}
                />
                汇聚中心（Hub）
              </h3>
              <Toggle
                variant="outline"
                size="sm"
                pressed={pickingHub}
                aria-pressed={pickingHub}
                onClick={() => onTogglePickHub(!pickingHub)}
                className="h-7 gap-1 px-2 text-[11px]"
                title="在地图上拾取汇聚中心"
              >
                <Crosshair className="h-3 w-3" />
                <span>{pickingHub ? '点击边或地图…' : '地图点选新中心'}</span>
              </Toggle>
            </div>
            {pickingHub && (
              <p className="m-0 text-[11px] text-primary">
                点击任意边可自动吸附到边线上，也可点击节点或空白处指定新中心。
              </p>
            )}
            {preview.is_new_hub && (
              <div className="rounded-md border border-primary/40 bg-primary/5 px-2.5 py-2 text-[11px] text-foreground tabular-nums">
                新建人工汇聚中心：{preview.hub_position[0].toFixed(6)}, {preview.hub_position[1].toFixed(6)}
              </div>
            )}
            <RadioGroup
              value={selectedRadio}
              onValueChange={value => {
                if (value !== '__custom__') {
                  onTogglePickHub(false);
                  onSelectHubNode(value);
                }
              }}
              className="gap-1.5"
            >
              {preview.nodes.map(node => {
                const radioId = `collapse-hub-${node.node_id}`;
                return (
                  <Label
                    key={node.node_id}
                    htmlFor={radioId}
                    className={cn(
                      'flex cursor-pointer items-center justify-between gap-2 rounded-lg border p-2 font-normal transition-colors',
                      !preview.is_new_hub && preview.hub_node_id === node.node_id
                        ? 'border-primary/40 bg-background shadow-2xs'
                        : 'border-border bg-muted/35 hover:bg-accent/50',
                    )}
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      <RadioGroupItem id={radioId} value={String(node.node_id)} />
                      <span className="truncate font-mono">{node.node_id}</span>
                    </span>
                    <span className="flex shrink-0 items-center gap-1">
                      {node.is_runway_interface && (
                        <Badge variant="secondary" className="h-4 px-1 text-[11px]">
                          跑道接口
                        </Badge>
                      )}
                      {node.has_parking_edge && (
                        <Badge variant="secondary" className="h-4 px-1 text-[11px] text-accent-amber">
                          机位点
                        </Badge>
                      )}
                      <span className="text-[11px] text-muted-foreground tabular-nums">度 {node.degree}</span>
                    </span>
                  </Label>
                );
              })}
            </RadioGroup>
          </section>

          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="m-0 text-xs font-semibold text-foreground">
                转角通行性验证（≤ {preview.max_turn_angle_deg}°）
              </h3>
              {preview.blocked_turn_count === 0 ? (
                <Badge variant="secondary" className="gap-1 text-[11px] text-accent-teal">
                  <CheckCircle2 className="h-3 w-3" />
                  全部通畅
                </Badge>
              ) : (
                <Badge variant="destructive" className="gap-1 text-[11px]">
                  <AlertTriangle className="h-3 w-3" />
                  {preview.blocked_turn_count} 处超限
                </Badge>
              )}
            </div>
            {preview.turn_checks.length === 0 ? (
              <p className="m-0 text-[11px] text-muted-foreground">外部接入边不足 2 条，无转角对。</p>
            ) : (
              <div className="space-y-1 rounded-md border border-border/70 bg-muted/25 p-1.5">
                {blockedTurns.map(renderTurnRow)}
                {passableTurns.length > 0 && (
                  <>
                    <Button
                      variant="ghost"
                      size="xs"
                      className="h-6 w-full justify-between px-2 text-[11px] font-normal text-muted-foreground"
                      onClick={() => setShowPassableTurns(open => !open)}
                    >
                      <span>
                        {blockedTurns.length > 0
                          ? `其余 ${passableTurns.length} 项通过`
                          : `${passableTurns.length} 项均通过`}
                      </span>
                      <ChevronDown className={cn('h-3 w-3 transition-transform', !showPassableTurns && '-rotate-90')} />
                    </Button>
                    {showPassableTurns && passableTurns.map(renderTurnRow)}
                  </>
                )}
              </div>
            )}
          </section>

          {preview.reconnected_edges.length > 0 && (
            <section className="space-y-1.5">
              <Button
                variant="ghost"
                size="xs"
                className="h-7 w-full justify-between px-1 text-xs font-semibold text-foreground"
                onClick={() => setShowReconnectedEdges(open => !open)}
              >
                <span>外部边重接策略（{preview.reconnected_edges.length}）</span>
                <ChevronDown className={cn('h-3.5 w-3.5 text-muted-foreground transition-transform', !showReconnectedEdges && '-rotate-90')} />
              </Button>
              {showReconnectedEdges && (
                <div className="space-y-0.5 rounded-md border border-border/70 bg-muted/25 p-1.5 text-[11px] tabular-nums">
                  {preview.reconnected_edges.map(edge => {
                    const key = edgeKey(edge.original_edge);
                    return (
                      <Button
                        key={key}
                        variant="ghost"
                        size="xs"
                        className="h-6 w-full justify-between px-1.5 text-[11px] font-normal"
                        onMouseEnter={() => setHoveredEdgeState({ preview, key })}
                        onMouseLeave={() =>
                          setHoveredEdgeState(current =>
                            current.preview === preview && current.key === key ? { preview, key: null } : current,
                          )
                        }
                      >
                        <span className="truncate font-mono text-muted-foreground">
                          {edge.outer_node} → Hub
                        </span>
                        <span className="shrink-0 text-foreground">{strategyLabels[edge.strategy]}</span>
                      </Button>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {preview.warnings.length > 0 && (
            <div className="space-y-1.5 rounded-md border border-destructive/30 bg-destructive/5 p-2.5">
              {preview.warnings.map(warning => (
                <p key={warning} className="m-0 text-[11px] leading-relaxed text-destructive">
                  {warning}
                </p>
              ))}
            </div>
          )}
        </div>
      </ScrollArea>

      <div className="flex shrink-0 items-center justify-end gap-2 border-t border-border bg-muted/30 px-5 py-3">
        <Button variant="outline" size="sm" onClick={onClose}>
          取消
        </Button>
        <Button variant="default" size="sm" onClick={() => void onConfirm()}>
          确认简化
        </Button>
      </div>
    </aside>
  );
}
