import type { ReactNode } from 'react';
import type { FlightItem } from '@/api/types';
import type { FlightCatalogueQuery } from '@/api/client';
import { Button } from '@/components/ui/button';
import { StatusBadge } from '@/components/ui/status-badge';
import { TableCell } from '@/components/ui/table';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { SortableTableHead, type SortDirection } from '@/components/ui/workbench-shell';
import { formatFlightLabel } from '@/domain/features';
import { SUPPLEMENTARY_STATUS } from '@/domain/statusPresentation';

export type FlightCatalogueSortColumn = NonNullable<FlightCatalogueQuery['sort_by']>;
const SORT_LABELS = {
  flight_number: '航班号',
  stand: '机位',
  runway: '跑道',
  point_count: '观测点',
  effective_point_count: '有效点',
  start_time: '开始时间',
} satisfies Record<FlightCatalogueSortColumn, string>;

const SORT_KINDS = {
  flight_number: 'identifier',
  stand: 'identifier',
  runway: 'identifier',
  point_count: 'numeric',
  effective_point_count: 'numeric',
  start_time: 'time',
} as const satisfies Record<FlightCatalogueSortColumn, 'identifier' | 'numeric' | 'time'>;

export function FlightCatalogueSortHead({ column, active, direction, disabled, onToggle }: {
  column: FlightCatalogueSortColumn;
  active: boolean;
  direction: SortDirection;
  disabled?: boolean;
  onToggle(): void;
}) {
  return <SortableTableHead kind={SORT_KINDS[column]}
    label={SORT_LABELS[column]} active={active} direction={direction}
    disabled={disabled} onToggle={onToggle} />;
}

export function FlightIdentifierCell({ item, color, hint, onActivate, children }: {
  item: FlightItem;
  color?: string;
  hint?: string;
  onActivate(): void;
  children?: ReactNode;
}) {
  return <TableCell kind="identifier">
    <div className="table-cell-content">
      {color && <span aria-hidden="true" className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: color }} />}
      <Tooltip>
        <TooltipTrigger asChild>
          <Button variant="ghost" size="xs" className="table-cell-link text-foreground" onClick={onActivate}>
            {formatFlightLabel(item)}
          </Button>
        </TooltipTrigger>
        <TooltipContent side="right" className="font-mono text-[11px]">{hint ?? item.flight_id}</TooltipContent>
      </Tooltip>
      {children}
      {item.is_issue && <StatusBadge dot={false} tone={SUPPLEMENTARY_STATUS.issue.tone} title={item.issue_reason || undefined}>
        {SUPPLEMENTARY_STATUS.issue.label}
      </StatusBadge>}
    </div>
  </TableCell>;
}

export function FlightObservationCountCell({ item, effective = false, onOpen }: {
  item: FlightItem; effective?: boolean; onOpen?(): void;
}) {
  const count = effective ? item.effective_point_count : item.point_count;
  return <TableCell kind="numeric">{onOpen && count
    ? <Button className="table-cell-link" variant="ghost" size="xs" onClick={onOpen}>{count}</Button>
    : count}</TableCell>;
}

export function FlightStartTimeCell({ item }: { item: FlightItem }) {
  return <TableCell kind="time">{item.start_time.replace('T', ' ').slice(0, 19)}</TableCell>;
}
