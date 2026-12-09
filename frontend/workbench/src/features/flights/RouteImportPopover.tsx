import { api } from '@/api/client';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useQueryClient } from '@tanstack/react-query';
import { Database } from '@phosphor-icons/react';
import { useState } from 'react';

import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Spinner } from '@/components/ui/spinner';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton, PopoverFooter } from '@/components/ui/workbench-shell';
import { routeQueryKeys } from '@/api/routeQueries';
import { cn } from '@/lib/utils';
import { useMatchSelectionStore } from '@/state/flights/useMatchSelectionStore';
import { flightQueryKeys } from '@/api/flightQueries';

interface RouteImportPopoverProps {
  disabled: boolean;
  selectionBlocked?: boolean;
  getSelected?(): string[] | null;
}

export function RouteImportPopover({ disabled, selectionBlocked = false, getSelected }: RouteImportPopoverProps) {

  const selectedCount = useMatchSelectionStore(store => store.matchSelection.size);
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [scope, setScope] = useState<'all' | 'selected'>('all');
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState('');
  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen && importing) return;
    if (nextOpen) setError('');
    setOpen(nextOpen);
  };

  const cancelImport = () => {
    setError('');
    setOpen(false);
  };

  const importToRouteLibrary = async () => {
    const keys = scope === 'selected' ? getSelected?.() : null;
    if (scope === 'selected' && (!keys?.length || selectionBlocked)) return;
    setImporting(true);
    setError('');
    try {
      const summary = await api.importMatchedRoutes({
        flight_keys: keys,
      });
      setOpen(false);
      if (summary.evaluated_flights === 0) {
        showStatus('当前范围内尚无匹配成功的航班可入库');
      } else {
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: routeQueryKeys.all }),
          queryClient.invalidateQueries({ queryKey: flightQueryKeys.catalogues() }),
        ]);
        showStatus(`路径库入库完成：评估 ${summary.evaluated_flights} 架次，去重 ${summary.unique_routes} 条（新增 ${summary.inserted_routes}、已存在 ${summary.existing_routes}）`);
      }
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : '入路径库失败';
      setError(message);
      showError(message);
    } finally {
      setImporting(false);
    }
  };

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <Tooltip>
        <TooltipTrigger asChild>
          <PopoverTrigger asChild>
            <IconActionButton
              variant="outline"
              size="icon-sm"
              disabled={disabled || importing}
              label="入路径库"
            >
              {importing ? <Spinner className="h-3.5 w-3.5" /> : <Database className="h-3.5 w-3.5" />}
            </IconActionButton>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent side="bottom">{importing ? '入库中…' : '入路径库'}</TooltipContent>
      </Tooltip>
      <PopoverContent align="end" className="w-72 space-y-3 p-3 text-xs">
        <div className="font-semibold text-foreground">写入路径库</div>
        <RadioGroup
          value={scope}
          onValueChange={value => setScope(value as 'all' | 'selected')}
          className="space-y-1.5"
          disabled={importing}
        >
          <Label className="flex cursor-pointer items-center gap-2 font-normal">
            <RadioGroupItem value="all" disabled={importing} />
            <span>全部已匹配航班</span>
          </Label>
          <Label
            className={cn(
              'flex items-center gap-2 font-normal',
              selectedCount > 0 && !importing
                ? 'cursor-pointer text-foreground'
                : 'cursor-not-allowed text-muted-foreground',
            )}
          >
            <RadioGroupItem value="selected" disabled={importing || selectionBlocked || selectedCount === 0} />
            <span>已勾选航班（{selectedCount}）</span>
          </Label>
        </RadioGroup>
        {error && (
          <Alert variant="destructive" className="px-2.5 py-1.5 text-xs">
            {error}
          </Alert>
        )}
        <PopoverFooter>
          <Button variant="ghost" size="sm" disabled={importing} onClick={cancelImport}>
            取消
          </Button>
          <Button
            variant="default"
            size="sm"
            disabled={importing || (scope === 'selected' && (selectionBlocked || selectedCount === 0))}
            onClick={() => void importToRouteLibrary()}
          >
            {importing && <Spinner className="h-3.5 w-3.5" />}
            {importing ? '入库中…' : '确认入库'}
          </Button>
        </PopoverFooter>
      </PopoverContent>
    </Popover>
  );
}
