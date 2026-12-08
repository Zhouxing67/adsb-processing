import { useState } from 'react';
import { Checks as CheckCheck, MinusCircle as MapPinOff, MapPinPlus, ArrowsClockwise as RefreshCw, ShieldWarning as ShieldAlert, X } from '@phosphor-icons/react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { IconActionButton, PopoverFooter } from '@/components/ui/workbench-shell';
import { cn } from '@/lib/utils';
import { RouteStatusRadioGroup } from './RouteReviewCells';

interface RouteBulkBarProps {
  selectedCount: number;
  selectedOnMapCount: number;
  selectablePageCount: number;
  totalFilteredCount: number;
  allPageSelected: boolean;
  allResultsChecked: boolean;
  addingProgress: { done: number; total: number } | null;
  detectingAnomalies?: boolean;
  canEdit?: boolean;
  batchSavingReview?: boolean;
  onTogglePage(): void;
  onToggleAllResults(checked: boolean): void;
  onClearSelection(): void;
  onAddSelectedToMap(): void;
  onReplacePageToMap(): void;
  onRemoveSelectedFromMap(): void;
  onCancelAddToMap(): void;
  onDetectSelectedAnomalies(): void;
  onBatchReview(status: string, note?: string | null): Promise<boolean>;
}

export function RouteBulkBar({
  selectedCount,
  selectedOnMapCount,
  selectablePageCount,
  totalFilteredCount,
  allPageSelected,
  allResultsChecked,
  addingProgress,
  detectingAnomalies = false,
  canEdit = false,
  batchSavingReview = false,
  onTogglePage,
  onToggleAllResults,
  onClearSelection,
  onAddSelectedToMap,
  onReplacePageToMap,
  onRemoveSelectedFromMap,
  onCancelAddToMap,
  onDetectSelectedAnomalies,
  onBatchReview,
}: RouteBulkBarProps) {
  const [reviewOpen, setReviewOpen] = useState(false);
  const [draftStatus, setDraftStatus] = useState<string>('verified');
  const [draftNote, setDraftNote] = useState('');
  const [clearNote, setClearNote] = useState(false);

  const handleCommitBatchReview = async () => {
    const normalizedNote = clearNote ? null : draftNote.trim() || undefined;
    if (await onBatchReview(draftStatus, normalizedNote)) {
      setReviewOpen(false);
    }
  };

  return (
    <div
      className={cn(
        'flex shrink-0 flex-wrap items-center justify-between gap-2 border-b px-4 py-1.5 transition-colors',
        selectedCount > 0 ? 'border-primary/20 bg-primary/5' : 'border-border bg-background',
      )}
    >
      <div className="flex flex-wrap items-center gap-3">
        <Label className="inline-flex cursor-pointer items-center gap-1.5 font-normal text-foreground">
          <Checkbox
            aria-label="选择本页可叠加路径"
            disabled={selectablePageCount === 0}
            checked={selectablePageCount > 0 && allPageSelected}
            onCheckedChange={onTogglePage}
          />
          <span>选择本页</span>
        </Label>
        <Label className="inline-flex cursor-pointer items-center gap-1.5 font-normal text-foreground">
          <Checkbox
            aria-label="选择全部结果"
            disabled={totalFilteredCount === 0}
            checked={totalFilteredCount > 0 && allResultsChecked}
            onCheckedChange={checked => onToggleAllResults(checked === true)}
          />
          <span>选择全部结果</span>
        </Label>
        {selectedCount > 0 && (
          <IconActionButton
            variant="ghost"
            size="icon-xs"
            label="清空所选路径"
            tooltip="清空所选路径"
            onClick={onClearSelection}
          >
            <X className="h-3.5 w-3.5" />
          </IconActionButton>
        )}
        <span
          className={cn(
            'font-mono text-[11px] tabular-nums',
            selectedCount > 0 ? 'font-medium text-primary' : 'text-muted-foreground/75',
          )}
        >
          已选 {selectedCount} 条
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          variant="outline"
          size="sm"
          disabled={!selectablePageCount || Boolean(addingProgress)}
          title="巡检本页路径"
          onClick={onReplacePageToMap}
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>本页替换到地图</span>
        </Button>
        <Button
          variant={selectedCount > 0 ? 'default' : 'outline'}
          size="sm"
          disabled={!selectedCount || Boolean(addingProgress)}
          onClick={onAddSelectedToMap}
        >
          <MapPinPlus className="h-3.5 w-3.5" />
          {addingProgress ? (
            <span className="tabular-nums">
              加入中 {addingProgress.done}/{addingProgress.total}
            </span>
          ) : (
            <span>所选加入地图</span>
          )}
        </Button>
        {addingProgress && (
          <Button variant="ghost" size="sm" onClick={onCancelAddToMap}>
            取消
          </Button>
        )}
        {canEdit && (
          <Popover
            open={reviewOpen}
            onOpenChange={next => {
              if (next) {
                setDraftStatus('verified');
                setDraftNote('');
                setClearNote(false);
              }
              setReviewOpen(next);
            }}
          >
            <PopoverTrigger asChild>
              <Button
                variant="outline"
                size="sm"
                disabled={!selectedCount || Boolean(addingProgress) || batchSavingReview}
                title="批量设定已选路径的审校状态"
              >
                <CheckCheck className="h-3.5 w-3.5" />
                <span>{batchSavingReview ? '审校中…' : '批量设状态'}</span>
              </Button>
            </PopoverTrigger>
            {reviewOpen && (
              <PopoverContent align="end" className="w-60 space-y-2.5 p-3">
                <div>
                  <div className="text-xs font-semibold text-foreground">批量设定状态</div>
                  <div className="mt-0.5 text-[11px] text-muted-foreground tabular-nums">
                    将对已选 {selectedCount} 条路径生效
                  </div>
                </div>
                <RouteStatusRadioGroup value={draftStatus} onValueChange={setDraftStatus} />
                <Input
                  aria-label="备注"
                  placeholder="新备注"
                  disabled={clearNote || batchSavingReview}
                  value={draftNote}
                  onChange={event => setDraftNote(event.target.value)}
                  onKeyDown={event => {
                    if (event.key === 'Enter') void handleCommitBatchReview();
                  }}
                />
                <Label className="flex items-center gap-2 font-normal">
                  <Checkbox
                    checked={clearNote}
                    disabled={batchSavingReview}
                    onCheckedChange={checked => setClearNote(checked === true)}
                  />
                  清空备注
                </Label>
                <PopoverFooter>
                  <Button variant="ghost" size="sm" onClick={() => setReviewOpen(false)}>
                    取消
                  </Button>
                  <Button
                    variant="default"
                    size="sm"
                    disabled={batchSavingReview || !selectedCount}
                    onClick={() => void handleCommitBatchReview()}
                  >
                    应用
                  </Button>
                </PopoverFooter>
              </PopoverContent>
            )}
          </Popover>
        )}
        <Button
          variant="outline"
          size="sm"
          disabled={!selectedCount || Boolean(addingProgress) || detectingAnomalies}
          title="检测闭合环路"
          onClick={onDetectSelectedAnomalies}
        >
          <ShieldAlert className="h-3.5 w-3.5" />
          <span>{detectingAnomalies ? '检测中…' : '检测已选'}</span>
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={!selectedOnMapCount || Boolean(addingProgress)}
          onClick={onRemoveSelectedFromMap}
        >
          <MapPinOff className="h-3.5 w-3.5" />
          <span>移出地图</span>
        </Button>
      </div>
    </div>
  );
}
