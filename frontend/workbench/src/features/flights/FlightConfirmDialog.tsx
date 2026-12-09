import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';

export type ConfirmDialogState = { kind: 'match'; keys: string[]; force: boolean; selectionBased?: boolean } | null;

interface FlightConfirmDialogProps {
  dialog: ConfirmDialogState;
  disabled?: boolean;
  onClose(): void;
  onConfirm(): void;
  onForceChange(force: boolean): void;
}

export function FlightConfirmDialog({
  dialog,
  disabled = false,
  onClose,
  onConfirm,
  onForceChange,
}: FlightConfirmDialogProps) {
  return (
    <AlertDialog open={dialog !== null} onOpenChange={open => { if (!open) onClose(); }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>提交航班匹配</AlertDialogTitle>
          <AlertDialogDescription>
            {`确认提交 ${dialog?.keys.length ?? 0} 条航班进行路径匹配？`}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <Label className="inline-flex cursor-pointer items-center gap-2 text-xs font-normal text-foreground">
          <Checkbox
            aria-label="强制重跑已匹配成功的航班"
            checked={Boolean(dialog?.force)}
            onCheckedChange={checked => onForceChange(checked === true)}
          />
          <span>重跑已匹配航班</span>
        </Label>
        <AlertDialogFooter>
          <AlertDialogCancel>取消</AlertDialogCancel>
          <AlertDialogAction disabled={disabled} onClick={onConfirm}>确认提交</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
