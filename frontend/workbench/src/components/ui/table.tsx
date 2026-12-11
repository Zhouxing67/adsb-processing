import { Button, type ButtonProps } from './button';
import * as React from 'react';
import { cn } from '@/lib/utils';

export type TableAlignment = 'left' | 'center' | 'right';
export type TableCellKind = 'text' | 'identifier' | 'numeric' | 'time' | 'selection' | 'sequence' | 'note';
interface TableProps extends React.HTMLAttributes<HTMLTableElement> { actionSlots?: number }
export interface TableHeadProps extends React.ThHTMLAttributes<HTMLTableCellElement> {
  kind?: TableCellKind;
  align?: TableAlignment;
  sticky?: 'start';
}
interface TableCellProps extends React.TdHTMLAttributes<HTMLTableCellElement> {
  kind?: TableCellKind;
  align?: TableAlignment;
  sticky?: 'start';
}
function columnAlignment(kind: TableCellKind, align?: TableAlignment): TableAlignment {
  return align ?? (kind === 'numeric' || kind === 'sequence' ? 'right' : kind === 'selection' ? 'center' : 'left');
}

export const Table = React.forwardRef<HTMLTableElement, TableProps>(({ className, actionSlots, style, ...props }, ref) => (
  <table
    ref={ref}
    className={cn('sheet-table', className)}
    data-action-slots={actionSlots}
    style={{ ...style, ...(actionSlots === undefined ? {} : { '--table-action-slots': actionSlots }) } as React.CSSProperties}
    {...props}
  />
));
Table.displayName = 'Table';

export const TableHeader = React.forwardRef<
  HTMLTableSectionElement,
  React.HTMLAttributes<HTMLTableSectionElement>
>(({ className, ...props }, ref) => (
  <thead ref={ref} className={className} {...props} />
));
TableHeader.displayName = 'TableHeader';

export const TableBody = React.forwardRef<
  HTMLTableSectionElement,
  React.HTMLAttributes<HTMLTableSectionElement>
>(({ className, ...props }, ref) => (
  <tbody ref={ref} className={className} {...props} />
));
TableBody.displayName = 'TableBody';

export const TableRow = React.forwardRef<
  HTMLTableRowElement,
  React.HTMLAttributes<HTMLTableRowElement>
>(({ className, ...props }, ref) => (
  <tr
    ref={ref}
    className={cn(
      'transition-colors',
      className,
    )}
    {...props}
  />
));
TableRow.displayName = 'TableRow';

export const TableHead = React.forwardRef<
  HTMLTableCellElement,
  TableHeadProps
>(({ className, kind = 'text', align, sticky, ...props }, ref) => (
  <th
    ref={ref}
    data-kind={kind}
    data-align={columnAlignment(kind, align)}
    data-sticky={sticky}
    className={className}
    {...props}
  />
));
TableHead.displayName = 'TableHead';

export const TableCell = React.forwardRef<
  HTMLTableCellElement,
  TableCellProps
>(({ className, kind = 'text', align, sticky, ...props }, ref) => (
  <td
    ref={ref}
    data-kind={kind}
    data-align={columnAlignment(kind, align)}
    data-sticky={sticky}
    className={className}
    {...props}
  />
));
TableCell.displayName = 'TableCell';


export function TableActionHead({ className, ...props }: TableHeadProps) {
  return <TableHead align="center" className={cn('table-actions', className)} {...props} />;
}

export function TableActionCell({ className, ...props }: TableCellProps) {
  return <TableCell align="center" className={cn('table-actions', className)} {...props} />;
}

/** Shared two-line layout; supplemental content may grow the row naturally. */
export function TableCellStack({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('table-cell-stack', className)} {...props} />;
}
export function TableSecondary({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('table-secondary', className)} {...props} />;
}
export function TableActions({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('table-action-group', className)} {...props} />;
}

/** Supplemental identifier action below the primary table value. */
export function TableSecondaryLink({ className, ...props }: ButtonProps) {
  return <Button variant="ghost" size="xs" className={cn('table-secondary-link', className)} {...props} />;
}
