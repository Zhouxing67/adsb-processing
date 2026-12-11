import { StatusBadge } from '@/components/ui/status-badge';
import { matchStatusPresentation, odStatusPresentation, SUPPLEMENTARY_STATUS } from '@/domain/statusPresentation';
import { ODRowActions } from './ODReview';
import type { FlightItem } from '@/api/types';
import { Crosshair, Scan, FileText, PushPinSlash as MapPinOff, PushPin as MapPinPlus, ArrowClockwise as RotateCw } from '@phosphor-icons/react';
import { memo } from 'react';

import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { TableActionCell, TableActions, TableCell, TableCellStack, TableSecondary, TableRow } from '@/components/ui/table';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { MATCH_FAILURE_TYPE_LABELS, MATCH_CONFLICT_LABELS, MOVEMENT_LABELS as movementLabels } from '@/domain/palette';
import { StandEditorCell } from './StandEditorCell';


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
    return candidate && <TableSecondary>
      候选 <span className="table-secondary-value">{candidate.value}</span> <StatusBadge dot={false} tone={odStatusPresentation(candidate.state).tone}>{odStatusPresentation(candidate.state).label}</StatusBadge>
    </TableSecondary>;
  };
  return (
    <TableRow
      data-flight-key={item.flight_key}
      data-current={isInspecting}
      onClick={event => {
        if (inspectionActive && !(event.target as HTMLElement).closest('button, input, [role="checkbox"], [role="combobox"]')) onInspect?.(item.flight_key);
      }}
      className="group workbench-state-item"
    >
      <TableCell kind="selection">
        <Checkbox
          aria-label={`选择航班 ${item.flight_id}`}
          checked={checked}
          disabled={retained}
          onCheckedChange={next => onToggleMatch(item.flight_key, next === true)}
        />
      </TableCell>
      <TableCell kind="identifier">
        <div className="table-cell-content">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="xs"
                className="table-cell-link text-foreground"
                onClick={() => onCopyFlightId(item.flight_id)}
              >
                {item.flight_number || item.flight_id}
              </Button>
            </TooltipTrigger>
            <TooltipContent side="right" className="font-mono text-[11px]">
              点击复制 {item.flight_id}
            </TooltipContent>
          </Tooltip>
          {retained && <StatusBadge dot={false}>{retentionLabel}</StatusBadge>}
          {isIssue && (
            <StatusBadge dot={false} tone={SUPPLEMENTARY_STATUS.issue.tone} title={item.issue_reason || undefined}>
              {SUPPLEMENTARY_STATUS.issue.label}
            </StatusBadge>
          )}
        </div>
      </TableCell>
      <TableCell>{movementLabels[item.movement_type] ?? '未知'}</TableCell>
      <TableCell kind="identifier">
        <TableCellStack>
          <StandEditorCell item={item} standOptions={standOptions} onSave={onSaveStand} />
          {candidateLabel('stand')}
        </TableCellStack>
      </TableCell>
      <TableCell kind="identifier">
        <TableCellStack>
          <span>{item.runway || <span className="text-muted-foreground">—</span>}</span>
          {candidateLabel('runway')}
        </TableCellStack>
      </TableCell>
      <TableCell>
        <StatusBadge tone={matchStatusPresentation(item.match.status).tone}>
          {matchStatusPresentation(item.match.status).label}
        </StatusBadge>
        {item.match.diagnostics?.conflicts.map(field => (
          <StatusBadge key={field} dot={false} tone="warning">{MATCH_CONFLICT_LABELS[field]}</StatusBadge>
        ))}
        {item.match.error && (
          <small className="ml-1.5 text-[11px] text-destructive" title={item.match.error}>
            {MATCH_FAILURE_TYPE_LABELS[item.match.failure_type ?? ''] ?? item.match.failure_type}
          </small>
        )}
      </TableCell>
      <TableCell kind="numeric">{item.point_count}</TableCell>
      <TableCell kind="time">
        {item.start_time.replace('T', ' ').slice(0, 19)}
      </TableCell>
      <TableActionCell>
        <TableActions>
          {onInspect && <IconActionButton inline label="巡检此航班" reveal="table" onClick={() => onInspect(item.flight_key)}><Scan className="h-3.5 w-3.5" /></IconActionButton>}
          <IconActionButton inline
            reveal="table"
            label="查看观测记录"
            tooltip="查看观测记录"
            onClick={() => onOpenDetail(item.flight_key)}
          >
            <FileText className="h-3.5 w-3.5" />
          </IconActionButton>
          <IconActionButton inline
            active={onMap}
            reveal={!onMap ? 'table' : undefined}
            label={onMap ? '移出地图' : '加入地图'}
            onClick={() => onToggleMap(item)}
          >
            {onMap ? <MapPinOff className="h-3.5 w-3.5" /> : <MapPinPlus className="h-3.5 w-3.5" />}
          </IconActionButton>
          {onMap && (
            <IconActionButton inline
              reveal="table"
              className="flight-locate-action"
              label="定位"
              tooltip="在地图中定位"
              onClick={() => onFocusFlight(item.flight_key)}
            >
              <Crosshair className="h-3.5 w-3.5" />
            </IconActionButton>
          )}
          <ODRowActions flightKey={item.flight_key} candidates={item.od_candidates ?? []} />
          {(retained || item.match.status === 'unmatched' || item.match.status === 'failed' || item.match.status === 'success') && (
            <IconActionButton inline
              reveal="table"
              label={item.match.status === 'unmatched' ? '匹配' : item.match.status === 'failed' ? '重试' : '重新匹配'}
              tooltip={item.match.status === 'unmatched' ? '匹配' : '重新匹配'}
              onClick={() => onRetryMatch(item.flight_key)}
            >
              <RotateCw className="h-3.5 w-3.5" />
            </IconActionButton>
          )}
        </TableActions>
      </TableActionCell>
    </TableRow>
  );
});
