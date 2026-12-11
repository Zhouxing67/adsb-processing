import { Path as Route, X } from '@phosphor-icons/react';
import type { SourceEdgeFeature } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { ScrollArea } from '@/components/ui/scroll-area';
import { SOURCE_TYPE_LABELS } from '@/domain/palette';

interface SourceEdgeDetailsProps {
  sourceEdge: SourceEdgeFeature;
  canEdit: boolean;
  onStartDerive?(sourceId: string): void;
  onClose(): void;
}

export function SourceEdgeDetails({
  sourceEdge,
  canEdit,
  onStartDerive,
  onClose,
}: SourceEdgeDetailsProps) {
  const p = sourceEdge.properties;
  const typeLabel = SOURCE_TYPE_LABELS[p.source_type] ?? p.source_type;

  return (
    <aside className="flex h-full min-h-0 w-full flex-col bg-background">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-5">
        <div className="min-w-0">
          <h2 className="m-0 truncate text-sm font-semibold text-foreground">原始来源线</h2>
          <p className="m-0 truncate font-mono text-xs text-muted-foreground">{p.source_id}</p>
        </div>
        <IconActionButton label="关闭来源线详情" onClick={onClose}>
          <X className="h-4 w-4" />
        </IconActionButton>
      </div>

      <ScrollArea className="min-h-0 flex-1">
        <div className="space-y-4 p-5 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge variant={p.source_type === 'osm' ? 'secondary' : 'outline'}>{typeLabel}</Badge>
            {p.aeroway && <Badge variant="outline">{p.aeroway}</Badge>}
            {p.derived_edge_count === 0 && (
              <Badge variant="outline" className="text-accent-amber">
                无派生边引用
              </Badge>
            )}
          </div>

          <dl className="grid grid-cols-[92px_1fr] gap-y-2 text-xs">
            <dt className="text-muted-foreground">来源标识</dt>
            <dd className="m-0 break-all font-mono text-foreground">{p.source_id}</dd>

            <dt className="text-muted-foreground">来源类型</dt>
            <dd className="m-0 text-foreground">{typeLabel}</dd>

            <dt className="text-muted-foreground">线路类型</dt>
            <dd className="m-0 text-foreground">{p.aeroway ?? '—'}</dd>

            <dt className="text-muted-foreground">ref</dt>
            <dd className="m-0 text-foreground">{p.ref ?? '—'}</dd>

            <dt className="text-muted-foreground">name</dt>
            <dd className="m-0 text-foreground">{p.name ?? '—'}</dd>

            <dt className="text-muted-foreground">OSM way ID</dt>
            <dd className="m-0 font-mono text-foreground">{p.osm_way_id ?? '—'}</dd>

            <dt className="text-muted-foreground">完整长度</dt>
            <dd className="m-0 tabular-nums text-foreground">{p.length_m.toFixed(1)} m</dd>

            <dt className="text-muted-foreground">引用派生边</dt>
            <dd className="m-0 tabular-nums text-foreground">{p.derived_edge_count} 条</dd>
          </dl>

          <p className="m-0 rounded-md bg-muted/60 p-2.5 leading-relaxed text-muted-foreground">
            此图层仅展示不可变的原始参考几何，不会修改当前图或影响路径匹配拓扑。
          </p>

          {canEdit && onStartDerive && (
            <Button
              size="sm"
              className="w-full gap-1.5"
              onClick={() => onStartDerive(p.source_id)}
            >
              <Route className="h-3.5 w-3.5" />
              从此来源线构造派生边
            </Button>
          )}
        </div>
      </ScrollArea>
    </aside>
  );
}
