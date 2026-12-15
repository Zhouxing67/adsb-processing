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
import type { PendingBulkMapConfirm } from './useMapBatchLoader';

interface MapBatchConfirmDialogProps {
  dialog: PendingBulkMapConfirm | null;
  onClose(): void;
}

export function MapBatchConfirmDialog({ dialog, onClose }: MapBatchConfirmDialogProps) {
  return (
    <AlertDialog open={dialog !== null} onOpenChange={open => { if (!open) onClose(); }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>批量加入地图</AlertDialogTitle>
          <AlertDialogDescription>
            {dialog
              ? `加入 ${dialog.count} ${dialog.measureWord}${dialog.unitLabel}，可能影响地图流畅度。`
              : ''}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>取消</AlertDialogCancel>
          <AlertDialogAction onClick={() => dialog?.onConfirm()}>
            继续加入
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
