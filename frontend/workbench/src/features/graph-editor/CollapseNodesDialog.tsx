import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, Crosshair, X } from 'lucide-react';
import type { EdgeIdentity, NodeId } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Toggle } from '@/components/ui/toggle';
import type { MapPreviewLine } from '@/features/map/MapView';
import { cn } from '@/lib/utils';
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

const HUB_POINT_COLOR = '#db2777';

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
  const [hoveredTurnKey, setHoveredTurnKey] = useState<string | null>(null);
  const [pinnedTurnKey, setPinnedTurnKey] = useState<string | null>(null);
  const [hoveredEdgeKey, setHoveredEdgeKey] = useState<string | null>(null);

  const activeTurnCheck = useMemo(() => {
    const key = hoveredTurnKey ?? pinnedTurnKey;
    if (!key) return null;
    return preview.turn_checks.find(item => turnCheckKey(item) === key) ?? null;
  }, [preview.turn_checks, hoveredTurnKey, pinnedTurnKey]);

  useEffect(() => {
    const highlightedEdges = new Set<string>();
    let highlightColor = '#147a6e';
    if (activeTurnCheck) {
      highlightedEdges.add(edgeKey(activeTurnCheck.edge_a));
      highlightedEdges.add(edgeKey(activeTurnCheck.edge_b));
      highlightColor = activeTurnCheck.passable ? '#1d5fa7' : '#dc2626';
    } else if (hoveredEdgeKey) {
      highlightedEdges.add(hoveredEdgeKey);
      highlightColor = '#c86428';
    }
    const hasFocus = highlightedEdges.size > 0;

    const overlays: MapPreviewLine[] = [
      ...preview.removed_internal_edges.map(item => ({
        geometry: item.geometry,
        color: '#c84040',
        dashed: true,
      })),
      ...preview.reconnected_edges.map(item => {
        const key = edgeKey(item.original_edge);
        const focused = highlightedEdges.has(key);
        return {
          geometry: item.geometry,
          color: focused ? highlightColor : hasFocus ? '#94a3b8' : '#147a6e',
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

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        if (pickingHub) {
          onTogglePickHub(false);
        } else {
          onClose();
        }
        return;
      }
      if (event.key === 'Enter' && !pickingHub) {
        const target = event.target;
        if (target instanceof HTMLElement && ['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(target.tagName)) {
          return;
        }
        event.preventDefault();
        void onConfirm();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [pickingHub, onTogglePickHub, onConfirm, onClose]);

  const selectedRadio = preview.is_new_hub ? '__custom__' : String(preview.hub_node_id ?? '');

  return (
    <aside className="details relative flex h-full w-full flex-col bg-background">
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-border px-5">
        <h2 className="m-0 text-[15px] font-semibold text-foreground">简化拓扑预览</h2>
        <Button variant="ghost" size="icon-xs" aria-label="关闭" onClick={onClose}>
          <X className="h-4 w-4" />
        </Button>
      </div>

      <ScrollArea className="min-h-0 flex-1">
        <div className="space-y-4 p-5 text-xs">
          <dl className="m-0 divide-y divide-border/70 tabular-nums">
            <div className="flex justify-between py-1.5">
              <dt className="text-muted-foreground">选区节点 / 移除节点</dt>
              <dd className="m-0 font-medium">
                {preview.node_ids.length} / {preview.removed_node_ids.length}
              </dd>
            </div>
            <div className="flex justify-between py-1.5">
              <dt className="text-muted-foreground">清除内部边</dt>
              <dd className="m-0 font-medium text-destructive">{preview.removed_internal_edges.length}</dd>
            </div>
            <div className="flex justify-between py-1.5">
              <dt className="text-muted-foreground">重接外部边</dt>
              <dd className="m-0 font-medium text-accent-teal">{preview.reconnected_edges.length}</dd>
            </div>
          </dl>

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
                title="开启后可点击任意边（自动吸附到边线上）、节点或空白地图作为新汇聚中心"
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
              {preview.nodes.map(node => (
                <Label
                  key={node.node_id}
                  className={cn(
                    'flex cursor-pointer items-center justify-between gap-2 rounded-lg border p-2 font-normal transition-colors',
                    !preview.is_new_hub && preview.hub_node_id === node.node_id
                      ? 'border-primary/40 bg-background shadow-2xs'
                      : 'border-border bg-muted/35 hover:bg-accent/50',
                  )}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <RadioGroupItem value={String(node.node_id)} />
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
              ))}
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
            <p className="m-0 text-[11px] text-muted-foreground">
              鼠标悬浮或点击下方条目，即可在地图上高亮对应的两条连接边。
            </p>
            {preview.turn_checks.length === 0 ? (
              <p className="m-0 text-[11px] text-muted-foreground">外部接入边不足 2 条，无转角对。</p>
            ) : (
              <div className="max-h-40 space-y-1 overflow-auto rounded-md border border-border/70 bg-muted/25 p-1.5 tabular-nums">
                {preview.turn_checks.map(check => {
                  const key = turnCheckKey(check);
                  const pinned = pinnedTurnKey === key;
                  return (
                    <Button
                      key={key}
                      variant="ghost"
                      size="xs"
                      className={cn(
                        'h-6 w-full justify-between px-2 text-[11px] font-normal',
                        check.passable
                          ? 'text-foreground hover:bg-accent'
                          : 'bg-destructive/10 font-medium text-destructive hover:bg-destructive/20 hover:text-destructive',
                        pinned && 'ring-1 ring-primary',
                      )}
                      onMouseEnter={() => setHoveredTurnKey(key)}
                      onMouseLeave={() => setHoveredTurnKey(current => (current === key ? null : current))}
                      onClick={() => setPinnedTurnKey(current => (current === key ? null : key))}
                    >
                      <span className="truncate font-mono">
                        {check.outer_a} ↔ {check.outer_b}
                      </span>
                      <span className="shrink-0">
                        {check.turn_angle_deg.toFixed(1)}° {check.passable ? '✓' : '✕'}
                      </span>
                    </Button>
                  );
                })}
              </div>
            )}
          </section>

          {preview.reconnected_edges.length > 0 && (
            <section className="space-y-1">
              <h3 className="m-0 text-xs font-semibold text-foreground">外部边重接策略</h3>
              <div className="max-h-28 space-y-0.5 overflow-auto rounded-md border border-border/70 bg-muted/25 p-1.5 text-[11px] tabular-nums">
                {preview.reconnected_edges.map(edge => {
                  const key = edgeKey(edge.original_edge);
                  return (
                    <Button
                      key={key}
                      variant="ghost"
                      size="xs"
                      className="h-6 w-full justify-between px-1.5 text-[11px] font-normal"
                      onMouseEnter={() => setHoveredEdgeKey(key)}
                      onMouseLeave={() => setHoveredEdgeKey(current => (current === key ? null : current))}
                    >
                      <span className="truncate font-mono text-muted-foreground">
                        {edge.outer_node} → Hub
                      </span>
                      <span className="shrink-0 text-foreground">{strategyLabels[edge.strategy]}</span>
                    </Button>
                  );
                })}
              </div>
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

          <p className="m-0 text-[11px] text-muted-foreground">
            原始 SourceNode 与 OSM SourceEdge 保持不可变；确认后可按 Ctrl+Z 一步撤销。
          </p>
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
