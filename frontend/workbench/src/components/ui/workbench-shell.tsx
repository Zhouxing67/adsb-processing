import * as React from 'react';
import { ArrowDown, ArrowUp, ArrowsDownUp as ArrowUpDown, CaretLeft as ChevronLeft, CaretRight as ChevronRight, CaretDoubleLeft as ChevronsLeft, CaretDoubleRight as ChevronsRight } from '@phosphor-icons/react';
import { cn } from '@/lib/utils';
import { Button } from './button';
import type { ButtonProps } from './button';
import { Input } from './input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './select';
import { Spinner } from './spinner';
import { TableHead, type TableHeadProps } from './table';
import { Tooltip, TooltipContent, TooltipTrigger } from './tooltip';

/** Standard 56px (h-14) top header shared by center views and rails to keep horizontal hairlines aligned. */
export function ViewHeader({
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLElement>) {
  return (
    <header
      className={cn(
        'flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border bg-background px-4',
        className,
      )}
      {...props}
    >
      {children}
    </header>
  );
}

/** Standard muted filter/toolbar strip positioned directly beneath ViewHeader. */
export function FilterBar({
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        'workbench-filter-bar shrink-0 border-b border-border bg-muted/60',
        className,
      )}
      {...props}
    >
      {children}
    </div>
  );
}

/** Native scrollable data-table wrapper that avoids Radix ScrollArea table-display quirks and preserves sticky headers. */
export function DataTableContainer({
  loading = false,
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLDivElement> & { loading?: boolean }) {
  return (
    <div className={cn('workbench-table-container relative min-h-0 min-w-0 flex-1 overflow-auto', className)} {...props}>
      {children}
      {loading && <LoadingOverlay />}
    </div>
  );
}

/** Unified loading overlay for async table/view fetches. */
export function LoadingOverlay({ className }: { className?: string }) {
  return (
    <div className={cn('absolute inset-0 z-10 grid cursor-wait place-items-center bg-background/45', className)}>
      <Spinner className="h-6 w-6" />
    </div>
  );
}

/** Standard bordered pagination footer for data views. */
export function PaginationFooter({
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLElement>) {
  return (
    <footer
      className={cn(
        'flex min-h-[45px] shrink-0 flex-wrap items-center justify-between gap-2 border-t border-border bg-background px-4 py-2',
        className,
      )}
      {...props}
    >
      {children}
    </footer>
  );
}

export interface TablePaginationProps {
  page: number;
  totalPages: number;
  totalItems: number;
  itemLabel?: string;
  pageSize?: number;
  pageSizeOptions?: readonly number[];
  disabled?: boolean;
  onPageChange(nextPage: number): void;
  onPageSizeChange?(nextSize: number): void;
}

const DEFAULT_PAGE_SIZE_OPTIONS = [20, 50, 100] as const;

/** Shared table pagination controls with first/prev/jump/next/last buttons and optional page-size selector. */
export function TablePagination({
  page,
  totalPages,
  totalItems,
  itemLabel = '条',
  pageSize,
  pageSizeOptions = DEFAULT_PAGE_SIZE_OPTIONS,
  disabled = false,
  onPageChange,
  onPageSizeChange,
}: TablePaginationProps) {
  const safeTotalPages = Math.max(0, totalPages);
  const [draft, setDraft] = React.useState(String(page));
  const [error, setError] = React.useState('');

  React.useEffect(() => {
    setDraft(String(page));
    setError('');
  }, [page]);

  const jump = () => {
    const value = Number(draft);
    if (!Number.isSafeInteger(value) || value < 1 || safeTotalPages < 1 || value > safeTotalPages) {
      setError(`页码范围为 1～${Math.max(1, safeTotalPages)}`);
      return;
    }
    setError('');
    if (value !== page) onPageChange(value);
  };

  const atFirst = disabled || page <= 1;
  const atLast = disabled || safeTotalPages <= 1 || page >= safeTotalPages;

  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-mono text-xs text-muted-foreground tabular-nums">
          共 {totalItems} {itemLabel}
          {safeTotalPages > 0 ? `，第 ${page} / ${safeTotalPages} 页` : ''}
        </span>
        {pageSize !== undefined && onPageSizeChange && (
          <Select
            value={String(pageSize)}
            disabled={disabled}
            onValueChange={value => {
              const nextSize = Number(value);
              if (Number.isSafeInteger(nextSize) && nextSize > 0 && nextSize !== pageSize) {
                onPageSizeChange(nextSize);
              }
            }}
          >
            <SelectTrigger aria-label="每页条数" className="h-7 w-[92px] text-xs tabular-nums">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {pageSizeOptions.map(option => (
                <SelectItem key={option} value={String(option)}>
                  {option} 条/页
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-1">
        <IconActionButton
          variant="outline"
          size="icon-sm"
          label="首页"
          tooltip="首页"
          disabled={atFirst}
          onClick={() => onPageChange(1)}
        >
          <ChevronsLeft className="h-3.5 w-3.5" />
        </IconActionButton>
        <IconActionButton
          variant="outline"
          size="icon-sm"
          label="上一页"
          tooltip="上一页"
          disabled={atFirst}
          onClick={() => onPageChange(Math.max(1, page - 1))}
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </IconActionButton>
        <div className="flex items-center gap-1 px-1 text-xs text-muted-foreground tabular-nums">
          <Input
            type="number"
            min={1}
            max={Math.max(1, safeTotalPages)}
            value={draft}
            disabled={disabled || safeTotalPages <= 1}
            aria-label="跳转页码"
            className="h-7 w-14 px-1.5 text-center font-mono text-xs tabular-nums"
            onChange={event => setDraft(event.target.value)}
            onBlur={jump}
            onKeyDown={event => {
              if (event.key === 'Enter') jump();
            }}
          />
          <span className="font-mono text-muted-foreground/80">/ {Math.max(1, safeTotalPages)}</span>
        </div>
        <IconActionButton
          variant="outline"
          size="icon-sm"
          label="下一页"
          tooltip="下一页"
          disabled={atLast}
          onClick={() => onPageChange(Math.min(safeTotalPages, page + 1))}
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </IconActionButton>
        <IconActionButton
          variant="outline"
          size="icon-sm"
          label="尾页"
          tooltip="尾页"
          disabled={atLast}
          onClick={() => onPageChange(safeTotalPages)}
        >
          <ChevronsRight className="h-3.5 w-3.5" />
        </IconActionButton>
        {error && <p className="m-0 ml-1 text-xs text-destructive">{error}</p>}
      </div>
    </>
  );
}

/** Standard footer row for popovers with right-aligned action buttons. */
export function PopoverFooter({
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn('flex items-center justify-end gap-1.5 border-t border-border pt-2', className)}
      {...props}
    >
      {children}
    </div>
  );
}

/** Standard dashed-underline trigger for inline-editable table cells. */
export const InlineEditTrigger = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = 'ghost', size = 'xs', ...props }, ref) => (
    <Button
      ref={ref}
      variant={variant}
      size={size}
      className={cn(
        'table-inline-edit h-auto rounded-none border-b border-dashed border-muted-foreground/60 px-0 py-0.5 text-[13px] font-normal text-foreground hover:border-foreground hover:bg-transparent',
        className,
      )}
      {...props}
    />
  ),
);
InlineEditTrigger.displayName = 'InlineEditTrigger';

export interface IconActionButtonProps extends Omit<ButtonProps, 'aria-label'> {
  label: string;
  tooltip?: React.ReactNode;
  tooltipSide?: 'top' | 'right' | 'bottom' | 'left';
  reveal?: 'table' | 'rail';
  inline?: boolean;
  active?: boolean;
  tone?: 'neutral' | 'success' | 'danger';
  busy?: boolean;
  disabledReason?: string;
}

/** State presentation only: callers retain availability and cancellation rules. */
export const IconActionButton = React.forwardRef<HTMLButtonElement, IconActionButtonProps>(
  ({ label, tooltip, tooltipSide = 'bottom', reveal, variant = 'ghost', size = 'icon-sm',
    inline = false, active = false, tone = 'neutral', busy = false, disabledReason,
    disabled, children, className, ...props }, ref) => {
    const button = <Button ref={ref} variant={variant} size={size} aria-label={label}
      aria-busy={busy || undefined} disabled={disabled}
      data-active={active} data-tone={tone} data-reveal={reveal ? 'hover' : undefined}
      className={cn('workbench-icon-action', inline && 'workbench-inline-action', className)} {...props}>
      {busy ? <Spinner /> : children}
    </Button>;
    return <Tooltip>
      <TooltipTrigger asChild>
        {disabled ? <span className="inline-flex" tabIndex={0} aria-label={disabledReason ?? label}>{button}</span> : button}
      </TooltipTrigger>
      <TooltipContent side={tooltipSide}>{disabled && disabledReason ? disabledReason : tooltip ?? label}</TooltipContent>
    </Tooltip>;
  },
);
IconActionButton.displayName = 'IconActionButton';

export interface ListItemCardProps extends React.LiHTMLAttributes<HTMLLIElement> {
  dotColor?: string;
  active?: boolean;
  actions?: React.ReactNode;
}

/** Shared compact card row for sidebar entity lists (e.g. stand clusters, stands in a cluster). */
export const ListItemCard = React.forwardRef<HTMLLIElement, ListItemCardProps>(
  ({ dotColor, active = false, actions, className, children, ...props }, ref) => (
    <li
      ref={ref}
      className={cn(
        'group flex items-center justify-between gap-1.5 rounded-md border bg-background px-2 py-1.5 text-xs transition-colors',
        active ? 'border-primary/50 bg-primary/5' : 'border-border/70 hover:border-primary/40',
        className,
      )}
      {...props}
    >
      <div className="flex min-w-0 flex-1 items-center gap-2">
        {dotColor && (
          <i
            className="h-2.5 w-2.5 shrink-0 rounded-full"
            style={{ background: dotColor }}
            aria-hidden="true"
          />
        )}
        {children}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-0.5">{actions}</div>}
    </li>
  ),
);
ListItemCard.displayName = 'ListItemCard';

export type SortDirection = 'asc' | 'desc';

export interface TableSortState<T extends string> {
  sortBy: T | null;
  sortDir: SortDirection;
}

export function cycleTableSort<T extends string>(
  current: TableSortState<T>,
  column: T,
): TableSortState<T> {
  if (current.sortBy !== column) return { sortBy: column, sortDir: 'desc' };
  if (current.sortDir === 'desc') return { sortBy: column, sortDir: 'asc' };
  return { sortBy: null, sortDir: 'desc' };
}

interface SortableTableHeadProps extends Pick<TableHeadProps, 'kind' | 'align'> {
  label: string;
  active: boolean;
  direction: SortDirection;
  disabled?: boolean;
  className?: string;
  onToggle(): void;
}

/** Sortable table header cell cycling desc -> asc -> default with accessible aria-sort state. */
export function SortableTableHead({
  label,
  active,
  direction,
  disabled = false,
  className,
  onToggle,
  kind,
  align,
}: SortableTableHeadProps) {
  const ariaSort = active ? (direction === 'asc' ? 'ascending' : 'descending') : 'none';
  const nextHint = !active ? '降序排列' : direction === 'desc' ? '升序排列' : '恢复默认排序';
  return (
    <TableHead aria-sort={ariaSort} className={className} kind={kind} align={align}>
      <Button
        variant="ghost"
        size="xs"
        disabled={disabled}
        title={active && direction === 'asc' ? nextHint : `${label}${nextHint}`}
        aria-label={`按${label}排序`}
        className={cn(
          'table-sort-trigger',
          active ? 'text-primary hover:text-primary' : 'text-muted-foreground hover:text-foreground',
        )}
        onClick={onToggle}
      >
        <span>{label}</span>
        {active ? (
          direction === 'asc' ? (
            <ArrowUp className="h-3 w-3" />
          ) : (
            <ArrowDown className="h-3 w-3" />
          )
        ) : (
          <ArrowUpDown className="h-3 w-3 opacity-50" />
        )}
      </Button>
    </TableHead>
  );
}
