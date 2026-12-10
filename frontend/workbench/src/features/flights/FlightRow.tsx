import { ODRowActions } from './ODReview';
import type { FlightItem } from '@/api/types';
import { Crosshair, FileText, MinusCircle as MapPinOff, MapPinPlus, ArrowClockwise as RotateCw } from '@phosphor-icons/react';
import { memo } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { TableActionCell, TableCell, TableRow } from '@/components/ui/table';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { OD_STATE_LABELS, MATCH_CONFLICT_LABELS, MOVEMENT_LABELS as movementLabels, MATCH_STATUS_LABELS as statusLabels } from '@/domain/palette';
import { cn } from '@/lib/utils';
import { StandEditorCell } from './StandEditorCell';

function statusBadgeVariant(status: string) {
  if (status === 'success') return 'success' as const;
  if (status === 'failed') return 'destructive' as const;
  return 'secondary' as const;
}

interface FlightRowProps {
  item: FlightItem;
  onInspect?(key: string): void;
  inspectionActive?: boolean;
  retained?: boolean;
  retentionLabel?: string;
  checked: boolean;
  onMap: boolean;
  isIssue: boolean;
  isInspecting: boolean;
  standOptions: string[];
  onToggleMatch(key: string, checked: boolean): void;
  onSaveStand(flightKey: string, standValue: string | null): Promise<void>;
  onOpenDetail(flightKey: string): void;
  onToggleMap(item: FlightItem): void;
  onFocusFlight(flightKey: string): void;
  onRetryMatch(flightKey: string): void;
  onCopyFlightId(flightId: string): void;
}

export const FlightRow = memo(function FlightRow({
  item,
  onInspect,
  inspectionActive = false,
  retained = false,
  retentionLabel = '已不符合筛选',
  checked,
  onMap,
  isIssue,
  isInspecting,
  standOptions,
  onToggleMatch,
  onSaveStand,
  onOpenDetail,
  onToggleMap,
  onFocusFlight,
  onRetryMatch,
  onCopyFlightId,
}: FlightRowProps) {
  const candidateLabel = (field: 'stand' | 'runway') => {
    const candidate = item.od_candidates?.find(c => c.field === field);
    return candidate && <span className="block text-xs text-muted-foreground">
      候选 {candidate.value} <Badge variant="secondary">{OD_STATE_LABELS[candidate.state]}</Badge>
    </span>;
  };
  return (
    <TableRow
      data-flight-key={item.flight_key}
      data-current={inspectionActive && isInspecting}
      onClick={event => {
        if (inspectionActive && !(event.target as HTMLElement).closest('button, input, [role="checkbox"], [role="combobox"]')) onInspect?.(item.flight_key);
      }}
      data-state={onMap ? 'selected' : undefined}
      className={cn('group', retained && 'bg-muted/30 [&>td:not(:last-child)]:text-muted-foreground [&>td:not(:last-child)]:opacity-60', isInspecting && 'bg-primary/5 shadow-[inset_3px_0_0_0_var(--primary)]')}
    >
      <TableCell>
        <Checkbox
          aria-label={`选择航班 ${item.flight_id}`}
          checked={checked}
          disabled={retained}
          onCheckedChange={next => onToggleMatch(item.flight_key, next === true)}
        />
      </TableCell>
      <TableCell>
        <div className="flex items-center gap-1.5">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="xs"
                className="h-auto px-0 py-0 font-mono text-xs font-medium text-foreground hover:bg-transparent hover:text-primary"
                onClick={() => onCopyFlightId(item.flight_id)}
              >
                {item.flight_number || item.flight_id}
              </Button>
            </TooltipTrigger>
            <TooltipContent side="right" className="font-mono text-[11px]">
              点击复制 {item.flight_id}
            </TooltipContent>
          </Tooltip>
          {retained && <Badge variant="outline">{retentionLabel}</Badge>}
          {isIssue && (
            <Badge
              dot
              variant="destructive"
              className="h-5 px-1.5 text-[11px]"
              title={item.issue_reason || '已归档到 match_issues'}
            >
              异常
            </Badge>
          )}
        </div>
      </TableCell>
      <TableCell className="text-xs text-muted-foreground">{movementLabels[item.movement_type] ?? '未知'}</TableCell>
      <TableCell>
        <StandEditorCell item={item} standOptions={standOptions} onSave={onSaveStand} />
        {candidateLabel('stand')}
      </TableCell>
      <TableCell className="font-mono text-xs tabular-nums text-foreground">
        {item.runway || <span className="text-muted-foreground">—</span>}
        {candidateLabel('runway')}
      </TableCell>
      <TableCell>
        <Badge dot variant={statusBadgeVariant(item.match.status)}>
          {statusLabels[item.match.status] || item.match.status}
        </Badge>
        {item.match.diagnostics?.conflicts.map(field => (
          <Badge key={field} variant="warning">{MATCH_CONFLICT_LABELS[field]}</Badge>
        ))}
        {item.match.error && (
          <small className="ml-1.5 text-[11px] text-destructive" title={item.match.error}>
            {item.match.failure_type}
          </small>
        )}
      </TableCell>
      <TableCell className="font-mono text-xs tabular-nums text-foreground">{item.point_count}</TableCell>
      <TableCell className="font-mono text-xs tabular-nums text-muted-foreground">
        {item.start_time.replace('T', ' ').slice(0, 19)}
      </TableCell>
      <TableActionCell>
        <div className="flex items-center gap-0.5">
          {onInspect && <IconActionButton label="巡检此航班" reveal="table" onClick={() => onInspect(item.flight_key)}><Crosshair className="h-3.5 w-3.5" /></IconActionButton>}
          <ODRowActions flightKey={item.flight_key} candidates={item.od_candidates ?? []} />
          <IconActionButton
            reveal="table"
            label="详情"
            tooltip="查看观测记录"
            onClick={() => onOpenDetail(item.flight_key)}
          >
            <FileText className="h-3.5 w-3.5" />
          </IconActionButton>
          <IconActionButton
            variant={onMap ? 'secondary' : 'ghost'}
            reveal={!onMap ? 'table' : undefined}
            className={onMap ? 'text-primary hover:text-primary' : undefined}
            label={onMap ? '移出地图' : '加入地图'}
            onClick={() => onToggleMap(item)}
          >
            {onMap ? <MapPinOff className="h-3.5 w-3.5" /> : <MapPinPlus className="h-3.5 w-3.5" />}
          </IconActionButton>
          {onMap && (
            <IconActionButton
              reveal="table"
              className="flight-locate-action"
              label="定位"
              tooltip="在地图中定位"
              onClick={() => onFocusFlight(item.flight_key)}
            >
              <Crosshair className="h-3.5 w-3.5" />
            </IconActionButton>
          )}
          {(retained || item.match.status === 'unmatched' || item.match.status === 'failed' || item.match.status === 'success') && (
            <IconActionButton
              reveal={item.match.status === 'success' ? 'table' : undefined}
              className={
                item.match.status === 'failed'
                  ? 'text-destructive hover:text-destructive'
                  : undefined
              }
              label={item.match.status === 'unmatched' ? '匹配' : item.match.status === 'failed' ? '重试' : '重新匹配'}
              tooltip={item.match.status === 'failed' ? '重新匹配' : '强制重新匹配'}
              onClick={() => onRetryMatch(item.flight_key)}
            >
              <RotateCw className="h-3.5 w-3.5" />
            </IconActionButton>
          )}
        </div>
      </TableActionCell>
    </TableRow>
  );
});
