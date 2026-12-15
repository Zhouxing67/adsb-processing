import { isComposingKey } from '@/lib/keyboard';
import type { StandCluster } from '@/api/types';
import { useSurfaceEditing } from './SurfaceEditing';
import { Check, Crosshair, PencilSimple as Pencil, Trash as Trash2, X } from '@phosphor-icons/react';
import { useEffect, useState } from 'react';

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
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ScrollArea } from '@/components/ui/scroll-area';
import { IconActionButton, ListItemCard } from '@/components/ui/workbench-shell';
import { formatClusterLabel } from '@/domain/features';
import { standClusterColor } from '@/domain/palette';

interface StandClusterPanelProps {
  clusters: StandCluster[];
  totalParkingEdges: number;
  clusteredParkingEdges: number;
  canEdit: boolean;
  activeClusterId?: number | null;
  onFocusCluster?(clusterId: number): void;
}

export function StandClusterPanel({
  clusters,
  totalParkingEdges,
  clusteredParkingEdges,
  canEdit,
  activeClusterId,
  onFocusCluster,
}: StandClusterPanelProps) {
  const editing = useSurfaceEditing();
  const graphBusy = editing?.busy ?? false;
  const [editingId, setEditingId] = useState<number | null>(null);
  const [draftName, setDraftName] = useState('');
  const [pendingDelete, setPendingDelete] = useState<StandCluster | null>(null);

  useEffect(() => {
    if (editingId !== null && !clusters.some(cluster => cluster.c_id === editingId)) {
      setEditingId(null);
      setDraftName('');
    }
  }, [clusters, editingId]);

  canEdit = canEdit && editing !== null;

  const startRename = (cluster: StandCluster) => {
    setEditingId(cluster.c_id);
    setDraftName(cluster.name ?? '');
  };

  const commitRename = async (cId: number) => {
    const result = await editing?.runGraphCommand('/api/stand-clusters/rename', {
      c_id: cId,
      name: draftName.trim() || null,
    });
    if (result != null) {
      setEditingId(null);
      setDraftName('');
    }
  };

  const removeCluster = async (cId: number) => {
    await editing?.runGraphCommand('/api/stand-clusters/delete', { c_id: cId });
    if (editingId === cId) setEditingId(null);
    setPendingDelete(null);
  };

  return (
    <section className="space-y-3 border-b border-border pb-5">
      <div className="flex items-center justify-between gap-2">
        <h3 className="m-0 text-xs font-semibold text-foreground">机位组</h3>
        <Badge variant="secondary" className="h-5 px-1.5 font-mono text-[11px] tabular-nums">
          {clusteredParkingEdges} / {totalParkingEdges}
        </Badge>
      </div>
      {clusters.length === 0 ? (
        <p className="m-0 text-[11px] text-muted-foreground">
          暂无机位组
        </p>
      ) : (
        <ScrollArea className="h-60 rounded-md border border-border/70 bg-muted/20 p-1.5">
          <ul className="m-0 grid list-none gap-1.5 p-0 pr-2">
            {clusters.map(cluster => {
              const editing = editingId === cluster.c_id;
              return (
                <ListItemCard
                  key={cluster.c_id}
                  dotColor={standClusterColor(cluster.c_id)}
                  active={activeClusterId === cluster.c_id}
                  actions={
                    editing ? (
                      <>
                        <IconActionButton
                          size="icon-xs"
                          disabled={graphBusy}
                          label="保存机位组名称"
                          tooltip="保存"
                          onClick={() => void commitRename(cluster.c_id)}
                        >
                          <Check className="h-3.5 w-3.5" />
                        </IconActionButton>
                        <IconActionButton
                          size="icon-xs"
                          disabled={graphBusy}
                          label="取消编辑"
                          tooltip="取消"
                          onClick={() => setEditingId(null)}
                        >
                          <X className="h-3.5 w-3.5" />
                        </IconActionButton>
                      </>
                    ) : (
                      <>
                        <Badge variant="outline" className="h-5 px-1.5 text-[11px] tabular-nums">
                          {cluster.stands.length}
                        </Badge>
                        {canEdit && (
                          <>
                            <IconActionButton
                              size="icon-xs"
                              disabled={graphBusy}
                              label={`重命名机位组 #${cluster.c_id}`}
                              tooltip="重命名"
                              onClick={() => startRename(cluster)}
                            >
                              <Pencil className="h-3 w-3" />
                            </IconActionButton>
                            <IconActionButton
                              size="icon-xs"
                              disabled={graphBusy}
                              label={`删除机位组 #${cluster.c_id}`}
                              tooltip="删除机位组"
                              onClick={() => setPendingDelete(cluster)}
                            >
                              <Trash2 className="h-3 w-3 text-destructive" />
                            </IconActionButton>
                          </>
                        )}
                      </>
                    )
                  }
                >
                  {editing ? (
                    <Input
                      autoFocus
                      onFocus={event => event.currentTarget.select()}
                      aria-label={`编辑机位组 #${cluster.c_id} 名称`}
                      className="h-6 text-xs"
                      value={draftName}
                      onChange={event => setDraftName(event.target.value)}
                      onKeyDown={event => {
                        if (isComposingKey(event.nativeEvent)) return;
                        if (event.key === 'Enter') void commitRename(cluster.c_id);
                        if (event.key === 'Escape') setEditingId(null);
                      }}
                    />
                  ) : onFocusCluster ? (
                    <Button
                      variant="ghost"
                      size="xs"
                      className="h-auto min-w-0 flex-1 justify-start gap-1 px-0 py-0 text-left font-normal text-foreground hover:bg-transparent hover:text-primary"
                      title="定位机位组"
                      onClick={() => onFocusCluster(cluster.c_id)}
                    >
                      <span className="truncate">{formatClusterLabel(cluster)}</span>
                      <Crosshair className="h-3 w-3 shrink-0 opacity-0 transition-opacity group-hover:opacity-60" />
                    </Button>
                  ) : (
                    <span className="truncate text-foreground" title={cluster.stand_refs.join(', ')}>
                      {formatClusterLabel(cluster)}
                    </span>
                  )}
                </ListItemCard>
              );
            })}
          </ul>
        </ScrollArea>
      )}

      <AlertDialog open={pendingDelete !== null} onOpenChange={open => { if (!open) setPendingDelete(null); }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>删除机位组？</AlertDialogTitle>
            <AlertDialogDescription>
              {pendingDelete
                ? `删除 ${formatClusterLabel(pendingDelete)}，含 ${pendingDelete.stands.length} 条机位边。可撤销。`
                : ''}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (pendingDelete) void removeCluster(pendingDelete.c_id);
              }}
            >
              确认删除
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}
