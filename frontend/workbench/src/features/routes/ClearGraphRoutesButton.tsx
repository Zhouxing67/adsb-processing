import { useState } from 'react';
import { Trash } from '@phosphor-icons/react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { routeQueryKeys } from '@/api/routeQueries';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { routeInspectionActions } from '@/state/routes/useRouteInspectionStore';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { invalidateRouteCaches } from './useRouteReviewMutations';

export function ClearGraphRoutesButton({ graphId, disabled, onCleared }: {
  graphId: string; disabled: boolean; onCleared(): void;
}) {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const params = { page: 1, page_size: 1 };
  const preview = useQuery({
    queryKey: routeQueryKeys.library(params),
    queryFn: ({ signal }) => api.routes(params, signal),
    enabled: open,
  });
  const clear = useMutation({
    mutationFn: () => api.clearGraphRoutes(graphId),
    onSuccess: async result => {
      await queryClient.cancelQueries({ queryKey: routeQueryKeys.all });
      mapActions.clearRoutes();
      useRouteTableInspectionStore.getState().stop();
      routeInspectionActions.selectAnomalies([]);
      queryClient.removeQueries({ queryKey: routeQueryKeys.geometries() });
      onCleared();
      setOpen(false);
      await invalidateRouteCaches(queryClient);
      routeInspectionActions.inspectFlights(null);
      routeInspectionActions.clearComparison();
      showStatus(`已删除 ${result.deleted_count} 条路径`);
    },
    onError: error => showError(error instanceof Error ? error.message : '清空路径库失败'),
  });
  const ready = preview.isSuccess && !preview.isFetching && preview.data.current_graph_id === graphId;
  return <>
    <IconActionButton label="清空当前图路径" disabled={disabled || clear.isPending}
      className="hover:text-destructive" onClick={() => setOpen(true)}><Trash /></IconActionButton>
    <AlertDialog open={open} onOpenChange={value => { if (!clear.isPending) setOpen(value); }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>清空当前图路径？</AlertDialogTitle>
          <AlertDialogDescription>
            {ready ? `将删除当前路网图的全部 ${preview.data.total} 条路径，不受筛选条件影响。此操作无法撤销，航班匹配结果保留。`
              : preview.isError ? '路径数量加载失败，请关闭后重试。' : '正在加载路径数量…'}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={clear.isPending}>取消</AlertDialogCancel>
          <AlertDialogAction className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            disabled={disabled || !ready || !preview.data?.total || clear.isPending}
            onClick={event => { event.preventDefault(); clear.mutate(); }}>
            {clear.isPending ? '清空中…' : '确认清空'}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </>;
}
