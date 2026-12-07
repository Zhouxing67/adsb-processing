import { X } from '@phosphor-icons/react';
import type { SourceEdgeFeature } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { SOURCE_TYPE_LABELS } from '@/domain/palette';

interface SourceOverlapPickerProps {
  candidates: SourceEdgeFeature[];
  onSelect(feature: SourceEdgeFeature): void;
  onClose(): void;
}

export function SourceOverlapPicker({
  candidates,
  onSelect,
  onClose,
}: SourceOverlapPickerProps) {
  if (candidates.length === 0) return null;

  return (
    <Card className="absolute left-1/2 top-16 z-[850] w-80 -translate-x-1/2 bg-background/95 p-3 shadow-md backdrop-blur-xs">
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="text-xs font-semibold text-foreground">
          此处有 {candidates.length} 条重叠来源线，请选择一条
        </span>
        <IconActionButton label="关闭重叠来源线选择" onClick={onClose}>
          <X className="h-3.5 w-3.5" />
        </IconActionButton>
      </div>
      <div className="flex max-h-60 flex-col gap-1.5 overflow-y-auto">
        {candidates.map(item => {
          const p = item.properties;
          const typeLabel = SOURCE_TYPE_LABELS[p.source_type] ?? p.source_type;
          return (
            <Button
              key={p.source_id}
              variant="outline"
              size="sm"
              className="h-auto w-full flex-col items-start gap-1 px-2.5 py-2 text-left font-normal"
              onClick={() => onSelect(item)}
            >
              <div className="flex w-full items-center justify-between gap-2">
                <span className="truncate font-mono text-xs font-medium text-foreground">
                  {p.source_id}
                </span>
                <span className="shrink-0 text-xs tabular-nums text-muted-foreground">
                  {p.length_m.toFixed(1)} m
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1">
                <Badge variant={p.source_type === 'osm' ? 'secondary' : 'outline'}>
                  {typeLabel}
                </Badge>
                {p.aeroway && <Badge variant="outline">{p.aeroway}</Badge>}
                {p.ref && <Badge variant="outline">ref {p.ref}</Badge>}
                {p.osm_way_id && (
                  <span className="font-mono text-xs text-muted-foreground">
                    way {p.osm_way_id}
                  </span>
                )}
              </div>
            </Button>
          );
        })}
      </div>
    </Card>
  );
}
