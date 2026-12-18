import { roleNames, type Choice } from '../surface/routing';
import { Crosshair, ArrowsOutSimple as Maximize2, X } from '@phosphor-icons/react';
import type {
  DeriveEndpointPreview,
  DeriveEndpointSpec,
  DeriveSourcePreview,
  EdgeIdentity,
  NodeId,
} from '@/api/types';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Separator } from '@/components/ui/separator';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { formatEdgeId } from '@/domain/features';
import { SOURCE_TYPE_LABELS } from '@/domain/palette';

export type DerivePickMode = 'source' | 'start' | 'end';

interface DeriveSourcePanelProps {
  preview: DeriveSourcePreview;
  pickMode: DerivePickMode;
  busy: boolean;
  onPickModeChange(mode: DerivePickMode): void;
  onUseWholeLine(): void;
  onApplyInterval(lo: number, hi: number): void;
  onUpdateEndpoint(which: 'start' | 'end', spec: DeriveEndpointSpec): void;
  onConfirm(): void;
  onCancel(): void;
}

function edgeValueKey(edge: EdgeIdentity): string {
  return `edge:${edge.u}|${edge.v}|${edge.key}`;
}

function actionLabel(endpoint: DeriveEndpointPreview): { text: string; tone: string } {
  if (endpoint.action === 'reuse_node') {
    return { text: `复用节点 ${endpoint.selected_reuse_node_id}`, tone: 'text-accent-teal' };
  }
  if (endpoint.action === 'split_edge' && endpoint.selected_attach_edge) {
    return {
      text: `接入并切分 ${formatEdgeId(endpoint.selected_attach_edge)}`,
      tone: 'text-primary',
    };
  }
  if (endpoint.planned_node_id) {
    return { text: `新建节点 ${endpoint.planned_node_id}`, tone: 'text-accent-amber' };
  }
  return { text: '新建节点', tone: 'text-accent-amber' };
}

interface EndpointCardProps {
  title: string;
  endpoint: DeriveEndpointPreview;
  picking: boolean;
  onStartPick(): void;
  onChange(spec: DeriveEndpointSpec): void;
}

function EndpointCard({
  title,
  endpoint,
  picking,
  onStartPick,
  onChange,
}: EndpointCardProps) {
  const summary = actionLabel(endpoint);
  const snapValue = endpoint.selected_snap_osm_node_id ?? '__exact__';
  const topologyValue =
    endpoint.action === 'reuse_node' && endpoint.selected_reuse_node_id
      ? `node:${endpoint.selected_reuse_node_id}`
      : endpoint.action === 'split_edge' && endpoint.selected_attach_edge
        ? edgeValueKey(endpoint.selected_attach_edge)
        : '__create__';

  const basePositionSpec: DeriveEndpointSpec = {
    station_m: endpoint.exact_station_m,
    snap_osm_node_id: endpoint.selected_snap_osm_node_id ?? null,
    create_new_node: false,
  };

  const handleSnapChange = (value: string) => {
    onChange({
      station_m: endpoint.exact_station_m,
      snap_osm_node_id: value === '__exact__' ? null : (value as NodeId),
      reuse_node_id: null,
      attach_edge: null,
      create_new_node: false,
    });
  };

  const handleTopologyChange = (value: string) => {
    if (value === '__create__') {
      onChange({
        ...basePositionSpec,
        reuse_node_id: null,
        attach_edge: null,
        create_new_node: true,
      });
      return;
    }
    if (value.startsWith('node:')) {
      onChange({
        ...basePositionSpec,
        reuse_node_id: value.slice(5) as NodeId,
        attach_edge: null,
        create_new_node: false,
      });
      return;
    }
    if (value.startsWith('edge:')) {
      const matched = endpoint.attachable_edges.find(item => edgeValueKey(item.edge) === value);
      if (matched) {
        onChange({
          ...basePositionSpec,
          reuse_node_id: null,
          attach_edge: matched.edge,
          create_new_node: false,
        });
      }
    }
  };

  const hasTopologyChoices =
    endpoint.reusable_nodes.length > 0 || endpoint.attachable_edges.length > 0;

  return (
    <section className="space-y-2.5 rounded-lg border border-border bg-muted/25 p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h3 className="m-0 text-xs font-semibold text-foreground">{title}</h3>
          <span className="text-xs tabular-nums text-muted-foreground">
            {endpoint.active_station_m.toFixed(1)} m
          </span>
        </div>
        <Button
          variant={picking ? 'default' : 'outline'}
          size="xs"
          className="gap-1"
          onClick={onStartPick}
        >
          <Crosshair className="h-3 w-3" />
          {picking ? '点击地图定位...' : '重选位置'}
        </Button>
      </div>

      <p className={`m-0 text-xs font-medium ${summary.tone}`}>{summary.text}</p>

      {endpoint.needs_disambiguation && (
        <p className="m-0 text-xs text-destructive">
          选择复用节点或独立建点。
        </p>
      )}

      {endpoint.snap_candidates.length > 0 && (
        <div className="space-y-1.5 pt-1">
          <span className="text-xs font-medium text-muted-foreground">位置与吸附</span>
          <RadioGroup value={snapValue} onValueChange={handleSnapChange} className="gap-1.5">
            <Label className="flex cursor-pointer items-start gap-2 rounded-md border border-border bg-background p-2 font-normal">
              <RadioGroupItem value="__exact__" className="mt-0.5" />
              <span className="text-xs tabular-nums text-foreground">
                精确位置（{endpoint.exact_station_m.toFixed(1)} m）
              </span>
            </Label>
            {endpoint.snap_candidates.map(candidate => (
              <Label
                key={`${candidate.id}-${candidate.source_index}`}
                className="flex cursor-pointer items-start gap-2 rounded-md border border-border bg-background p-2 font-normal"
              >
                <RadioGroupItem value={candidate.id} className="mt-0.5" />
                <span className="text-xs tabular-nums text-foreground">
                  吸附到 OSM {candidate.id}，沿线 {candidate.source_station_m.toFixed(1)} m（偏移{' '}
                  {candidate.offset_m.toFixed(1)} m）
                </span>
              </Label>
            ))}
          </RadioGroup>
        </div>
      )}

      {hasTopologyChoices && (
        <div className="space-y-1.5 pt-1">
          <span className="text-xs font-medium text-muted-foreground">节点与边接入</span>
          <RadioGroup value={topologyValue} onValueChange={handleTopologyChange} className="gap-1.5">
            <Label className="flex cursor-pointer items-start gap-2 rounded-md border border-border bg-background p-2 font-normal">
              <RadioGroupItem value="__create__" className="mt-0.5" />
              <span className="text-xs text-foreground">独立新建节点</span>
            </Label>
            {endpoint.reusable_nodes.map(node => (
              <Label
                key={node.node_id}
                className="flex cursor-pointer items-start gap-2 rounded-md border border-border bg-background p-2 font-normal"
              >
                <RadioGroupItem value={`node:${node.node_id}`} className="mt-0.5" />
                <span className="text-xs tabular-nums text-foreground">
                  复用既有节点 {node.node_id}，距离 {node.distance_m.toFixed(2)} m，节点度数 {node.degree}
                </span>
              </Label>
            ))}
            {endpoint.attachable_edges.map(item => (
              <Label
                key={edgeValueKey(item.edge)}
                className="flex cursor-pointer items-start gap-2 rounded-md border border-border bg-background p-2 font-normal"
              >
                <RadioGroupItem value={edgeValueKey(item.edge)} className="mt-0.5" />
                <span className="text-xs tabular-nums text-foreground">
                  接入并切分边 {formatEdgeId(item.edge)}
                  {item.ref ? ` (${item.ref})` : ''}，距离 {item.distance_m.toFixed(2)} m
                </span>
              </Label>
            ))}
          </RadioGroup>
        </div>
      )}
    </section>
  );
}

export function DeriveSourcePanel({
  preview,
  pickMode,
  busy,
  onPickModeChange,
  onUseWholeLine,
  onApplyInterval,
  onUpdateEndpoint,
  onConfirm,
  onCancel,
}: DeriveSourcePanelProps) {
  useKeyboardShortcuts(
    [{ key: 'Escape', allowInInput: true, label: '取消来源构造', category: '确认面板', onTrigger: onCancel }],
    { scope: 'dialog' },
  );

  const { source, coverage } = preview;
  const typeLabel = SOURCE_TYPE_LABELS[source.source_type] ?? source.source_type;
  const coverageLabel =
    coverage.status === 'uncovered'
      ? '完全未覆盖'
      : coverage.status === 'covered'
        ? '完全已覆盖'
        : '部分已覆盖';

  return (
    <aside className="flex h-full min-h-0 w-full flex-col bg-background">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-5">
        <div className="min-w-0">
          <h2 className="m-0 truncate text-sm font-semibold text-foreground">从来源构造派生边</h2>
          <p className="m-0 truncate font-mono text-xs text-muted-foreground">{source.source_id}</p>
        </div>
        <IconActionButton label="取消来源构造预览" onClick={onCancel}>
          <X className="h-4 w-4" />
        </IconActionButton>
      </div>

      <ScrollArea className="min-h-0 flex-1">
        <div className="space-y-4 p-4 text-xs">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant={source.source_type === 'osm' ? 'secondary' : 'outline'}>
                {typeLabel}
              </Badge>
              {source.aeroway && <Badge variant="outline">{source.aeroway}</Badge>}
              {source.ref && <Badge variant="outline">ref {source.ref}</Badge>}
              <Badge
                variant={coverage.status === 'uncovered' ? 'secondary' : 'outline'}
                className={
                  coverage.status === 'covered'
                    ? 'text-destructive'
                    : coverage.status === 'partial'
                      ? 'text-accent-amber'
                      : 'text-accent-teal'
                }
              >
                {coverageLabel}
              </Badge>
            </div>

            <div className="flex items-center justify-between gap-2 text-xs tabular-nums text-muted-foreground">
              <span>
                区间 [{preview.source_start_m.toFixed(1)}, {preview.source_end_m.toFixed(1)}] m，
                长 {preview.length_m.toFixed(1)} m{preview.reversed ? '（反向）' : ''}
              </span>
              <Button variant="ghost" size="xs" className="gap-1" onClick={onUseWholeLine}>
                <Maximize2 className="h-3 w-3" />
                整线
              </Button>
            </div>
            {source.osm_way_id && (
              <p className="m-0 font-mono text-xs text-muted-foreground">
                OSM way {source.osm_way_id}，总长 {source.length_m.toFixed(1)} m
              </p>
            )}
          </div>

          {preview.review_role && <Alert><AlertDescription>无法确认原运行用途，构造后请复核。</AlertDescription></Alert>}
          {preview.inherited_role && <p>继承用途 {roleNames[preview.inherited_role as Choice]}</p>}
          {preview.block_reason && (
            <Alert variant="destructive">
              <AlertDescription className="text-xs">{preview.block_reason}</AlertDescription>
            </Alert>
          )}

          {coverage.status === 'partial' && coverage.missing_intervals.length > 0 && (
            <div className="space-y-1.5 rounded-lg border border-border bg-muted/30 p-2.5">
              <span className="text-xs font-medium text-foreground">
                缺失段，点击贴合端点
              </span>
              <div className="flex flex-wrap gap-1.5">
                {coverage.missing_intervals.map(([lo, hi]) => (
                  <Button
                    key={`${lo}-${hi}`}
                    variant="outline"
                    size="xs"
                    className="tabular-nums"
                    onClick={() => onApplyInterval(lo, hi)}
                  >
                    采用 [{lo.toFixed(1)}, {hi.toFixed(1)}] m
                  </Button>
                ))}
              </div>
            </div>
          )}

          <Separator />

          <EndpointCard
            title="起点"
            endpoint={preview.start}
            picking={pickMode === 'start'}
            onStartPick={() => onPickModeChange(pickMode === 'start' ? 'source' : 'start')}
            onChange={spec => onUpdateEndpoint('start', spec)}
          />

          <EndpointCard
            title="终点"
            endpoint={preview.end}
            picking={pickMode === 'end'}
            onStartPick={() => onPickModeChange(pickMode === 'end' ? 'source' : 'end')}
            onChange={spec => onUpdateEndpoint('end', spec)}
          />
        </div>
      </ScrollArea>

      <div className="flex shrink-0 justify-end gap-2 border-t border-border bg-background px-4 py-3">
        <Button variant="outline" size="sm" onClick={onCancel} disabled={busy}>
          取消
        </Button>
        <Button
          variant="default"
          size="sm"
          disabled={!preview.can_submit || busy}
          onClick={onConfirm}
        >
          确认构造
        </Button>
      </div>
    </aside>
  );
}
